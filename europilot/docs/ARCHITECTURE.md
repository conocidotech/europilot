# Europilot architecture

## Layers

| Layer | Where | What it does |
|---|---|---|
| Backend | `server/api/` (app.europilot.eu) | device heartbeat and telemetry, feature flags (Ed25519-signed), device registration (`/v2/pilotauth/`), the web dashboard. Deployed with `server/api/deploy.sh`. |
| Data gateway | `gateway/` | builds **signed map tiles** from OSM (roads, roundabouts, bumps, signs, residential score, comfort speed) and serves NDW data. The device never queries live: it reads tiles. |
| Device daemons | `europilot/` | run on the comma under openpilot's manager (see below), publish on the msgq bus. |
| Planner hook | `europilot/easing.py` | `CruiseEasing.apply()` lowers `v_cruise` from the daemons' advisory targets; one call in `longitudinal_planner.py`. |
| UI | `openpilot/selfdrive/ui/mici/onroad/europilot_overlays.py` + widgets | the easing pill, sign and lane-closure heads-ups; one call in `augmented_road_view.py`. Settings toggles in the mici settings screen. |

### Device daemons (`openpilot/system/manager/process_config.py`)

| Process | Module | Publishes | Runs |
|---|---|---|---|
| `europilotd` | `europilot.gateway` | `euNdwMatrixSigns` | onroad |
| `europilot_speedlimitd` | `europilot.speed_limit` | `euSpeedLimit` (fused limit + easing targets) | onroad |
| `europilot_osmd` | `europilot.osm.daemon` | `euMapAdvisory` (matched road, signs, bumps, curves, roundabouts) | onroad |
| `europilot_heartbeatd` | `europilot.heartbeat` | — (posts to app.europilot.eu, signed with the device key) | always |
| `europilot_hudstreamd` | `europilot.hud_stream` | — (read-only LAN stream for a phone) | when `EuropilotHudStream` |

All of them are **advisory**: `selfdrived.py` does not treat one of them dying as
`processNotRunning`, and `plannerd.py` ignores `euSpeedLimit` for its validity checks. A dead
daemon means stock behaviour, never a disengagement.

### Messages

Our cereal messages are the upstream `CustomReservedN` slots, renamed: structs in
`openpilot/cereal/custom.capnp`, fields `euNdwMatrixSigns` / `euMapAdvisory` / `euSpeedLimit`
(@107/@108/@110) in `log.capnp`. Only the names change, never the IDs or the struct type ids;
`europilot/tools/capnp_reserved_check.py` enforces that in CI.

### Branding

`europilot/branding.py`, two one-line hooks:
- **Images:** `gui_app.texture()` looks in `europilot/overlay/assets/` before the upstream assets. To swap a logo or icon, add a file with the upstream path (`images/spinner_comma.png` is our boot logo); new images are named `europilot_*`. Nothing is copied over upstream files, so the device checkout stays clean.
- **Text:** `UnifiedLabel.text` renames the product "openpilot" to "Europilot". comma's own services (data sharing, comma.ai/terms, connect.comma.ai pairing), "upstream openpilot", and paths/URLs/identifiers stay as they are.

### Params

Our keys live in `europilot/params_keys.inc`, pulled into `common/params_keys.h` by one
`#include` after the last upstream key. Every `Europilot*Easing` toggle is off by default.

## Safety rules every feature follows

1. **Only lower.** A target can reduce the cruise speed, never raise it, never above the limit.
2. **Opt-in.** New driving behaviour sits behind a `Europilot*` param, default off.
3. **Fail closed / fail to stock.** Stale, missing, NaN or out-of-range data means no target;
   exceptions in a daemon loop are caught and published as "invalid".
4. **The driver wins.** The accelerator overrides any easing; the planner's own limits stay.
5. **No new floor surprises.** Targets below the planner floor are dropped deliberately
   (`EU_MIN_*_KPH` in `easing.py`), never silently.

## Staying mergeable

| Piece | Where | Role |
|---|---|---|
| Pinned base | `europilot/UPSTREAM_BASE` | the upstream release commit our stack sits on |
| Touchpoint list | `europilot/UPSTREAM_TOUCHPOINTS.md` | every modified upstream file, with reason and owner |
| Budget CI | `.github/workflows/upstream-budget.yaml` | fails on an unlisted touchpoint, or on a `log.capnp` change beyond renaming |
| Sync | `europilot/tools/upstream_sync.py <tag>` | replays our net diff on a new release in its own worktree, follows upstream renames, regenerates `app.pot`/`uv.lock`, runs the tests, and only then moves the base |
| Canary | `.github/workflows/upstream-rebase-canary.yaml` | nightly: does our stack still apply on upstream master? Lists conflicting files |

A hook is placed on a line upstream rarely touches (`europilot/test_hook_anchors.py` guards
that), because a one-line hook still conflicts when upstream edits the line next to it.
