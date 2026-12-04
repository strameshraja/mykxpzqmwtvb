#!/usr/bin/env bash
# Pull the latest App.jsx / app.py from GitHub, rebuild the page and restart the app:
#   cd ~/meridian && bash deploy/update.sh
set -euo pipefail
APP="$(cd "$(dirname "$0")/.." && pwd)"
cd "$APP"
git pull --ff-only
grep -viE '^\s*metatrader5' requirements.txt > /tmp/meridian-req.txt 2>/dev/null && .venv/bin/pip install -q -r /tmp/meridian-req.txt || true
npm ci --silent
npm run build
sudo rsync -a --delete "$APP/dist/" /var/www/meridian/
sudo systemctl restart meridian
sleep 3
systemctl --no-pager --lines=15 status meridian
