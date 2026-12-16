#!/usr/bin/env python3
import os
import threading
import time

from openpilot.cereal import messaging
from openpilot.system.ui.lib.application import gui_app
from openpilot.selfdrive.ui.layouts.main import MainLayout
from openpilot.selfdrive.ui.mici.layouts.main import MiciMainLayout
from openpilot.selfdrive.ui.ui_state import ui_state

BIG_UI = gui_app.big_ui()


def set_core_affinity(cores: set[int]):
  # every thread follows the renderer: they take the GIL it needs, and on its core they only run while it waits for vsync.
  # on another core, that core's realtime processes can preempt one holding the GIL, stalling the renderer for a frame
  os.sched_setaffinity(0, cores)
  for thread in threading.enumerate():
    try:
      if thread.native_id is not None:  # None until it's started
        os.sched_setaffinity(thread.native_id, cores)
    except ProcessLookupError:  # it's already gone
      pass


def main():
  # Europilot: the UI runs at normal (SCHED_OTHER) scheduling and must never
  # preempt the driving stack. At RT SCHED_FIFO priority ("above plannerd and
  # radard") a heavy mici render frame preempted locationd/paramsd/plannerd/radard
  # mid-loop, so they published valid=False -- a cascade selfdrived reports as
  # commIssue ("TAKE CONTROL IMMEDIATELY"). No core pinning either: the isolated
  # cores are unreachable for a SCHED_OTHER task, so the scheduler places us.

  gui_app.init_window("UI")
  if BIG_UI:
    MainLayout()
  else:
    MiciMainLayout()

  pm = messaging.PubMaster(['uiDebug'])
  for should_render, frame_time, cpu_time in gui_app.render():
    extra_start = time.monotonic()
    ui_state.update()

    if should_render:
      extra_cpu = time.monotonic() - extra_start
      msg = messaging.new_message('uiDebug')
      msg.uiDebug.cpuTimeMillis = (cpu_time + extra_cpu) * 1000
      msg.uiDebug.frameTimeMillis = frame_time * 1000
      pm.send('uiDebug', msg)


if __name__ == "__main__":
  main()
