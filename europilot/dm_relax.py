"""Europilot (EUROPILOT-60, moved out of upstream in EUROPILOT-75): stretch the
driver-monitoring vision timeouts when the driving model is confident.

openpilot/selfdrive/monitoring/policy.py mixes this into DriverMonitoring with
three one-line hooks (class base, __init__, update). With the opt-in param
EuropilotConfidenceDM off, or confidence low/unavailable, the factor is 1.0 and
behaviour is exactly stock. The stretch is capped and only lengthens the time
before an attention nag; it never disables monitoring, and _set_policy ignores
it once the orange (alert-2) stage is reached.
"""

import numpy as np

CONF_RELAX_LO = 0.6          # confidence at/below this -> no relaxation
# Tuned again in EUROPILOT-60 from HI 0.95 / MAX 1.5: on the comma four the nags
# landed at a median applied factor of 1.31 -- confident, but rarely at 0.95.
# Full stretch now from 0.85, capped at 2x: first nag after at most 10 s of
# eyes off the road (stock 5 s), orange after 16 s, terminal after 26 s.
CONF_RELAX_HI = 0.85         # confidence at/above this -> full relaxation
CONF_RELAX_MAX_FACTOR = 2.0  # cap: vision timeouts at most 2x longer


class ConfidenceRelaxSettings:
  """Mixed into openpilot's DRIVER_MONITOR_SETTINGS (class attributes)."""
  _CONF_RELAX_LO = CONF_RELAX_LO
  _CONF_RELAX_HI = CONF_RELAX_HI
  _CONF_RELAX_MAX_FACTOR = CONF_RELAX_MAX_FACTOR


class ConfidenceRelaxMixin:
  """Mixed into openpilot's DriverMonitoring. Expects self.settings to be a ConfidenceRelaxSettings."""

  def _init_confidence_relax(self, params_cls):
    # Read once; toggling needs a restart like the other europilot flags. Read
    # defensively: an unknown key means the feature isn't shipped, i.e. stock.
    self.vision_timeout_factor = 1.0
    try:
      self._conf_relax_enabled = params_cls().get_bool("EuropilotConfidenceDM")
    except Exception:
      self._conf_relax_enabled = False

  def _model_confidence(self, sm):
    """Conservative driving confidence in [0,1] from the model's disengage /
    steer-override predictions (the onroad confidence ball's signal).
    Worst-case over the horizon; 0.0 if unavailable."""
    try:
      pred = sm['modelV2'].meta.disengagePredictions
      brake = max(pred.brakeDisengageProbs or [1.0])
      steer = max(pred.steerOverrideProbs or [1.0])
      return (1.0 - brake) * (1.0 - steer)
    except Exception:
      return 0.0

  def _set_confidence_relax(self, confidence):
    if not self._conf_relax_enabled or not np.isfinite(confidence):
      self.vision_timeout_factor = 1.0
      return
    c = min(max(confidence, 0.0), 1.0)
    self.vision_timeout_factor = float(np.interp(
      c, [self.settings._CONF_RELAX_LO, self.settings._CONF_RELAX_HI],
      [1.0, self.settings._CONF_RELAX_MAX_FACTOR]))

  def _update_confidence_relax(self, sm, demo):
    # demo runs stock; fails safe to stock
    self._set_confidence_relax(0.0 if demo else self._model_confidence(sm))
