# europilot API (app.europilot.eu)

FastAPI app on 85.9.210.239, systemd unit `europilot-api` (uvicorn, 2 workers, 127.0.0.1:8100).
Until EUROPILOT-80 it lived only on the server; `main.py` and `templates/` here were copied
from `/opt/europilot-api` unchanged on 2026-12-12 (sha256 identical).

**Not in this repo, on purpose:** `keys/` (Ed25519 flag-signing key, admin token = session
secret, Microsoft SSO config) and `flags.db` (users, devices, telemetry, rides). They stay on
the server. Losing `keys/private.key` invalidates every signed flag set on the devices.

- Tests: `pip install -r requirements.txt pytest && pytest -q tests` (throwaway keys in a temp dir).
- Deploy: on the server, from a checkout: `sudo bash server/api/deploy.sh <ref>`. Backup in
  `/opt/europilot-api/.releases/`, automatic rollback when `/health` is not 200.
