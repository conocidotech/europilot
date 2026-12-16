# Europilot setup

## On a comma four: switch from openpilot to Europilot

There is no one-line installer yet. The switch is done over SSH, in place, in the existing
openpilot checkout at `/data/openpilot`; nothing is flashed and the old version stays one
`git checkout` away. `europilot/tools/deploy_smoketest.sh` automates steps 3–6 and adds a
bus smoke test; the manual steps are below.

> Built and run on the **comma four** (mici UI). The comma 3X uses the other UI
> (`selfdrive/ui/layouts`), where only part of Europilot's screens exist; the daemons and
> the planner hook are the same, but this is not tested there.

**1. Park.** Car off or at least offroad; nothing below may run while driving.

**2. SSH in.** On the comma: *settings → developer*: enable SSH and add your GitHub username
for the key. Then `ssh comma@<ip of the comma>`.

**3. Remember where you are** (for rollback):
```
cd /data/openpilot
git rev-parse HEAD > /data/openpilot.prev
```

**4. Fetch Europilot:**
```
git remote add europilot https://github.com/conocidotech/europilot.git   # with a token if the repo is private
git fetch --depth=1 europilot master
git checkout -B europilot europilot/master
git submodule sync --recursive && git submodule update --init --recursive
git lfs pull || true
```

**5. Switch off self-updates.** Europilot devices are updated by hand (decision and reasons in
[`europilot/OTA.md`](../OTA.md)):
```
uv run python -c "from openpilot.common.params import Params; Params().put_bool('DisableUpdates', True)"
```

**6. Build and reboot:**
```
export UV_CACHE_DIR=/data/uv_cache      # / and /home are small on a comma four
uv run scons -j"$(nproc)" && sudo reboot
```
The first build recompiles cereal with our messages and takes a while.

**7. Turn features on.** All driving features are off after the switch. On the comma:
*settings → toggles*: camera & section easing, roundabout, curve, speed bump, residential
comfort speed. Each asks for a restart. Language: *settings → device → language → Nederlands* (alerts switch at once, the rest after a restart).

**8. Check.** Back onroad, the device shows up as online on
[app.europilot.eu/devices](https://app.europilot.eu/devices) within a minute (heartbeat).

### Updating

Repeat step 4 with `git fetch --depth=1 europilot master && git checkout -B europilot europilot/master`
plus the submodule line, then step 6.

### Back to stock openpilot

```
cd /data/openpilot
git checkout -f "$(cat /data/openpilot.prev)" && git submodule update --init --recursive
uv run python -c "from openpilot.common.params import Params; Params().put_bool('DisableUpdates', False)"
uv run scons -j"$(nproc)" && sudo reboot
```

## Development

Python 3.12, a checkout of this repo:

```
pip install pytest ruff cryptography pycapnp
PYTHONPATH=. python -m pytest -q europilot gateway --noconftest   # what CI runs
ruff check europilot/ gateway/
```

| Part | Tests | Notes |
|---|---|---|
| Device code (`europilot/`) | `pytest europilot` | pure modules; anything needing numpy or a built cereal is skipped here |
| Gateway (`gateway/`) | `pytest gateway` | tile building, OSM/NDW parsing |
| Backend (`server/api/`) | `cd server/api && pip install -r requirements.txt && pytest -q tests` | own CI job `api`; deploy with `sudo bash server/api/deploy.sh <ref>` on the server |
| Upstream openpilot | upstream's `tests` workflow | needs the full openpilot environment (scons build) |

Before a PR also run the two upstream checks; see [CONTRIBUTING.md](CONTRIBUTING.md).
