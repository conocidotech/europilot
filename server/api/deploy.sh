#!/usr/bin/env bash
# Deploy the europilot API (app.europilot.eu) from a checkout of this repo. EUROPILOT-80.
#
#   sudo bash server/api/deploy.sh [<git-ref>]     run ON the server, from the repo checkout
#
# Copies main.py, templates/ and requirements.txt into $APP (keys/ and flags.db stay
# untouched), keeps the previous version in $APP/.releases/<timestamp>, restarts the
# service and rolls back automatically when /health does not answer 200 within 20 s.
set -euo pipefail
APP=${APP:-/opt/europilot-api}
SERVICE=${SERVICE:-europilot-api}
HEALTH=${HEALTH:-http://127.0.0.1:8100/health}
SRC=$(cd "$(dirname "$0")" && pwd)
REF=${1:-}

if [ -n "$REF" ]; then
  git -C "$SRC" fetch -q origin
  git -C "$SRC" checkout -q --detach "$REF"
fi
[ -f "$SRC/main.py" ] && [ -d "$SRC/templates" ] || { echo "geen main.py/templates in $SRC" >&2; exit 1; }
[ -f "$APP/keys/admin.token" ] || { echo "$APP/keys ontbreekt: dit is geen geinstalleerde API" >&2; exit 1; }

TS=$(date +%Y%m%d-%H%M%S)-$$
BK="$APP/.releases/$TS"
mkdir -p "$BK"
cp -a "$APP/main.py" "$APP/templates" "$BK/"
[ -f "$APP/requirements.txt" ] && cp -a "$APP/requirements.txt" "$BK/"
cp -a "$APP/flags.db" "$BK/flags.db"
echo "backup: $BK"

rollback() {
  echo "ROLLBACK naar $BK" >&2
  rm -rf "$APP/templates"
  cp -a "$BK/main.py" "$BK/templates" "$APP/"
  systemctl restart "$SERVICE"
  exit 2
}

install -o root -g root -m 0755 "$SRC/main.py" "$APP/main.py"
rm -rf "$APP/templates"; cp -r "$SRC/templates" "$APP/templates"; chown -R www-data:www-data "$APP/templates"
install -m 0644 "$SRC/requirements.txt" "$APP/requirements.txt"
"$APP/venv/bin/pip" install -q -r "$APP/requirements.txt" || rollback
systemctl restart "$SERVICE"

for _ in $(seq 20); do
  if [ "$(curl -s -o /dev/null -w '%{http_code}' "$HEALTH")" = "200" ]; then
    echo "live: $(git -C "$SRC" rev-parse --short HEAD 2>/dev/null || echo onbekend) -- /health 200"
    exit 0
  fi
  sleep 1
done
rollback
