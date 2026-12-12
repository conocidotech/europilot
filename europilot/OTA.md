# Europilot updates (EUROPILOT-43)

## How updates work
`system/updated/updated.py` does not talk to a comma API. It runs
`git ls-remote` / `git fetch origin <branch>` in an OverlayFS staging area
(`/data/safe_staging`). Whatever `origin` points to is the update source.
The installer (`selfdrive/ui/installer/installer.cc`) sets `origin` to
`https://github.com/conocidotech/europilot.git`.

## Decision: we roll out ourselves (12-12-2026, Glenn)
* `DisableUpdates=1` on every Europilot device. Devices never fetch on their
  own; we deploy a tested build by hand (fetch, `scons`, reboot).
* Reason: an update channel needs a reachable remote and a tested release
  branch. Without one, every update check fails, and after
  `HOURS_NO_CONNECTIVITY_MAX = 27` hours onroad (plus the route count)
  `hardwared.py` refuses to go onroad (`startup_conditions["up_to_date"]`).
  With `DisableUpdates=1` that condition is always met, so a device keeps
  driving no matter whether GitHub is reachable.
* `HOURS_NO_CONNECTIVITY_MAX` stays at the upstream value (27). It only matters
  once updates are switched on again.
* `UpdaterTargetBranch` is therefore not exposed in the UI. Revisit together with
  a release branch if devices should update themselves.

## AGNOS (the OS image)
Reused from comma: `system/hardware/tici/agnos.json` points at
`commadist.azureedge.net`, unchanged. We do not build or host AGNOS images.
`europilot/test_ota_config.py` fails if that ever changes silently.
