# Upstream touchpoints (EUROPILOT-10)

Every upstream openpilot file we MODIFY is a future merge conflict. This list is
the budget: `europilot/tools/upstream_touchpoints.py` compares the tree with the
pinned base in `europilot/UPSTREAM_BASE` and fails (exit 2) on a modified upstream
file that is not listed here, or on a row that no longer touches upstream.
Files we ADD (new modules, tests, images, `app_nl.po`) are not touchpoints.

Measured 12-12-2026 against base `6939d172e` (openpilot v0.11.2 merge): **27 files** (26 + installer.cc from EUROPILOT-43).
Target from the story: three hooks (process, service, UI entrypoint). Each row
below says whether it can move into our own registry; shrinking the list is
follow-up work, not part of this measurement.

Owner = the story that made the change; `—` = came in with an early merge
without a story code.

| File | Reason | Owner | Can it go? |
|---|---|---|---|
| `.gitattributes` | LFS/attributes for europilot assets | — | yes, review |
| `README.md` | Europilot README instead of openpilot's | — | keep (by design) |
| `openpilot/cereal/custom.capnp` | our message structs in the reserved CustomReservedN slots (comma's sanctioned place) | EUROPILOT-63 | keep (by design) |
| `openpilot/cereal/log.capnp` | renames customReserved0/1/3 to euNdwMatrixSigns/euMapAdvisory/euSpeedLimit; IDs @107/@108/@110 unchanged, as the comment in log.capnp prescribes | — | keep (rename is upstream's own instruction; contradicts story criterion 5) |
| `openpilot/cereal/services.py` | registers our services | — | hook: target touchpoint |
| `openpilot/common/params_keys.h` | Europilot params (confidence relax, bump easing) | EUROPILOT-60, EUROPILOT-63 | done (EUROPILOT-75): one `#include` of `europilot/params_keys.inc`, anchored after the last key (`Version`) so new upstream keys don't touch its context |
| `openpilot/selfdrive/controls/lib/longitudinal_planner.py` | bump easing in the planner | EUROPILOT-63 | done (EUROPILOT-75): 3 hook lines into `europilot/easing.py`; the apply-call sits right after `reset_state` (stable on upstream master 4f3eb3f8fe, the MPC lines below it are not) |
| `openpilot/selfdrive/controls/plannerd.py` | optional eu inputs to the planner | — | keep: already one statement; its test reads this file |
| `openpilot/selfdrive/monitoring/policy.py` | confidence relax for driver monitoring | EUROPILOT-60 | done (EUROPILOT-75): 6 hook lines into `europilot/dm_relax.py` |
| `openpilot/selfdrive/selfdrived/events.py` | speedTooHigh chimes once instead of repeating | — | review |
| `openpilot/selfdrive/selfdrived/selfdrived.py` | advisory europilot processes never cause processNotRunning | — | keep: two lines; its test reads this file |
| `openpilot/selfdrive/ui/installer/installer.cc` | origin points at conocidotech/europilot | EUROPILOT-43 | keep (by design) |
| `openpilot/selfdrive/ui/layouts/home.py` | europilot wordmark in the header | — | UI entrypoint candidate |
| `openpilot/selfdrive/ui/mici/layouts/home.py` | europilot branding on the comma four home | — | UI entrypoint candidate |
| `openpilot/selfdrive/ui/mici/layouts/settings/device/device_layout.py` | language choice on the comma four | EUROPILOT-74 | review |
| `openpilot/selfdrive/ui/mici/layouts/settings/toggles.py` | on-device toggles for the four easing features | EUROPILOT-67 | review |
| `openpilot/selfdrive/ui/mici/onroad/alert_renderer.py` | translate alerts when drawn | EUROPILOT-74 | review |
| `openpilot/selfdrive/ui/mici/onroad/augmented_road_view.py` | europilot onroad overlays (easing pill, sign and lane-closure heads-ups) | EUROPILOT-66/70/71 | done (EUROPILOT-78): one call `eu_overlays(self).render(...)` after the HUD + one import at the end of the file; widgets live in `mici/onroad/europilot_overlays.py` |
| `openpilot/selfdrive/ui/mici/onroad/model_renderer.py` | europilot accent green on the engaged path | — | done (EUROPILOT-78): one changed line, colour inline (no import) |
| `openpilot/selfdrive/ui/mici/widgets/button.py` | translate widget text when drawn | EUROPILOT-74 | upstream PR candidate |
| `openpilot/selfdrive/ui/mici/widgets/dialog.py` | translate dialog text when drawn | EUROPILOT-74 | upstream PR candidate |
| `openpilot/selfdrive/ui/onroad/augmented_road_view.py` | draws the europilot HUD | — | UI entrypoint candidate |
| `openpilot/selfdrive/ui/translations/app.pot` | generated: includes mici and alert strings | EUROPILOT-74 | regenerate after a sync, never hand-merge |
| `openpilot/selfdrive/ui/translations/languages.json` | adds Nederlands | EUROPILOT-8 | upstream PR candidate |
| `openpilot/selfdrive/ui/translations/update_translations.py` | runs our extractor for mici/alert strings | EUROPILOT-74 | review |
| `openpilot/selfdrive/ui/ui.py` | starts the europilot UI parts | — | UI entrypoint: target touchpoint |
| `openpilot/selfdrive/ui/ui_state.py` | subscribes the UI to euSpeedLimit | EUROPILOT-66 | hook: target touchpoint |
| `openpilot/system/manager/process_config.py` | registers our processes | — | hook: target touchpoint |
| `openpilot/system/ui/lib/application.py` | `texture()` looks in `europilot/overlay/assets/` first: every logo/icon swap is a new file (replaced the spinner.py edit) | EUROPILOT-7 | keep (by design) |
| `openpilot/system/ui/widgets/label.py` | `UnifiedLabel.text` renames the product "openpilot" to "Europilot" (`europilot/branding.py`); comma services stay comma | EUROPILOT-7 | keep (by design) |
| `uv.lock` | cryptography for Ed25519 | EUROPILOT-63 | regenerate after a sync, never hand-merge |

## Syncing to a new upstream release (EUROPILOT-76)

```
git fetch upstream --tags
python europilot/tools/upstream_sync.py v0.11.3          # worktree ../europilot-sync-v0.11.3
```

The script replays our **net** diff (`UPSTREAM_BASE..master`) onto the release in a separate
worktree on `sync/<tag>`; master is never touched. A plain rebase does not work for us: our
history merges upstream, and replaying it commit by commit conflicts on the very first commit.

- Files we deleted stay deleted, also when upstream changed them (reported as such).
- Generated files (`app.pot`, `uv.lock`) take upstream's copy and are regenerated, never merged.
  Regeneration needs the openpilot dependencies; without them the script stops with exit 3.
- Exit **2** lists the conflicts per file; resolve in the worktree and run again with `--keep`.
- Only when the europilot tests and this touchpoint meter are green does `UPSTREAM_BASE` move,
  and the script makes `land/<tag>`: a merge whose tree is the sync result, with master and
  `sync/<tag>` as parents. Open the PR from `land/<tag>`, not from `sync/<tag>` (that one
  would re-conflict on every hunk resolved here).

Rehearsal against upstream master (`4f3eb3f8f`, 2026-12-12, 304 commits past v0.11.2):
2 deleted workflows kept deleted, **8 conflicting files** (one to three blocks each: README.md,
params_keys.h, longitudinal_planner.py, plannerd.py, mici device_layout.py, model_renderer.py,
button.py, ui.py), 183 files applied cleanly.
