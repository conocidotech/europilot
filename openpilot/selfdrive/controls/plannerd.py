#!/usr/bin/env python3
from opendbc.car.structs import car
from openpilot.common.params import Params
from openpilot.common.realtime import Priority, config_realtime_process
from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.controls.lib.ldw import LaneDepartureWarning
from openpilot.selfdrive.controls.lib.longitudinal_planner import LongitudinalPlanner
import openpilot.cereal.messaging as messaging


# Europilot inputs that must never gate the plan's validity (see SubMaster below).
EU_OPTIONAL = ['euSpeedLimit']


def main():
  config_realtime_process(5, Priority.CTRL_LOW)

  cloudlog.info("plannerd is waiting for CarParams")
  params = Params()
  CP = messaging.log_from_bytes(params.get("CarParams", block=True), car.CarParams)
  cloudlog.info("plannerd got CarParams: %s", CP.brand)

  ldw = LaneDepartureWarning()
  longitudinal_planner = LongitudinalPlanner(CP)
  pm = messaging.PubMaster(['longitudinalPlan', 'driverAssistance'])
  sm = messaging.SubMaster(['carControl', 'carState', 'controlsState', 'vehicleParameters', 'radarState', 'modelV2', 'selfdriveState',
                            'euSpeedLimit'],  # Europilot: optional camera-easing cruise target
                           poll='modelV2',
                           # Europilot: euSpeedLimit is optional and is published invalid whenever no
                           # limit is known (no GPS fix, no map). Upstream's plan/driverAssistance
                           # validity is sm.all_checks() over every input, so without these lists one
                           # missing limit marks the whole plan invalid -> commIssue -> no engagement.
                           # sm.valid['euSpeedLimit'] still carries the real flag for the easing.
                           ignore_alive=EU_OPTIONAL, ignore_avg_freq=EU_OPTIONAL, ignore_valid=EU_OPTIONAL)

  while True:
    sm.update()
    if sm.updated['modelV2']:
      longitudinal_planner.update(sm)
      longitudinal_planner.publish(sm, pm)

      ldw.update(sm.frame, sm['modelV2'], sm['carState'], sm['carControl'])
      msg = messaging.new_message('driverAssistance')
      msg.valid = sm.all_checks()
      msg.driverAssistance.leftLaneDeparture = ldw.left
      msg.driverAssistance.rightLaneDeparture = ldw.right
      pm.send('driverAssistance', msg)


if __name__ == "__main__":
  main()
