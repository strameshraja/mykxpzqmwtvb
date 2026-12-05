#!/usr/bin/env bash
# STRAMESHRAJA web app - one-time setup on a Debian server (run as the normal user, NOT root):
#   cd ~/meridian && bash deploy/server-setup.sh
# Safe to run again: it skips what is already done and never overwrites an existing .env or app.db.
set -euo pipefail
APP="$(cd "$(dirname "$0")/.." && pwd)"
ME="$(whoami)"
WEB=/var/www/meridian
echo "== app folder: $APP   user: $ME"

echo "== 1/7 system packages + India time zone (the 9:15 / 9:20 schedulers use the server clock)"
sudo timedatectl set-timezone Asia/Kolkata
sudo apt-get update -y
sudo apt-get install -y python3 python3-venv python3-pip git sqlite3 nginx fonts-dejavu-core nodejs npm curl rsync cron nano

echo "== 2/7 Python environment (MetaTrader5 is Windows-only and is skipped)"
[ -d "$APP/.venv" ] || python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install --upgrade pip wheel
if [ -f "$APP/requirements.txt" ]; then
  grep -viE '^\s*metatrader5' "$APP/requirements.txt" > /tmp/meridian-req.txt || true
  "$APP/.venv/bin/pip" install -r /tmp/meridian-req.txt
fi
"$APP/.venv/bin/pip" install flask flask-cors python-dotenv requests pandas matplotlib pillow openpyxl reportlab \
  websocket-client breeze-connect cryptography || true
[ -f "$APP/IndianStockMCP/requirements.txt" ] && grep -viE '^\s*(pytest|fastmcp)' "$APP/IndianStockMCP/requirements.txt" > /tmp/meridian-req2.txt \
  && "$APP/.venv/bin/pip" install -r /tmp/meridian-req2.txt     # Stock Analyzer: yfinance, numpy ...
"$APP/.venv/bin/pip" install neo-api-client || echo "   (Kotak neo-api-client did not install - only needed for Kotak Neo)"

echo "== 3/7 .env (created once with a NEW secret key; fill in the rest yourself)"
if [ ! -f "$APP/.env" ]; then
  KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
  cat > "$APP/.env" <<ENV
# Server settings - keep this file private (chmod 600, never in Git)
SECRET_KEY=$KEY
FLASK_DEBUG=0
PORT=5000
COOKIE_SECURE=1
FRONTEND_ORIGIN=https://strameshraja.com
APP_DB=$APP/app.db
TG_FONT=/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf
# --- fill these in (same names as on your PC's .env) ---
ADMIN_USERNAME=strameshraja
ADMIN_PASSWORD=
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=
SMTP_PASS=
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
# STOCK_MCP_DIR=$APP/IndianStockMCP
# TG_BULLISH_MEDIA=$APP/media/bull.gif
ENV
  chmod 600 "$APP/.env"
  echo "   created $APP/.env  -> edit it: nano $APP/.env"
else
  echo "   $APP/.env already exists - left as it is"
fi

echo "== 4/7 build the web page (npm run build -> dist/) and publish it to $WEB"
cd "$APP"
npm ci
npm run build
sudo mkdir -p "$WEB"
sudo rsync -a --delete "$APP/dist/" "$WEB/"

echo "== 5/7 nginx: the page from $WEB, /api/* to Flask on 127.0.0.1:5000 (live price streams unbuffered)"
sudo cp "$APP/deploy/nginx-meridian.conf" /etc/nginx/sites-available/meridian
sudo ln -sf /etc/nginx/sites-available/meridian /etc/nginx/sites-enabled/meridian
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t
sudo systemctl enable --now nginx
sudo systemctl reload nginx

echo "== 6/7 app.py as a service (starts on boot, restarts if it stops)"
sed -e "s#__USER__#$ME#g" -e "s#__APP__#$APP#g" "$APP/deploy/meridian.service" | sudo tee /etc/systemd/system/meridian.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable meridian
if [ -f "$APP/app.db" ]; then sudo systemctl restart meridian; echo "   started"; else
  echo "   NOT started yet: copy app.db from your PC first (or start it empty: sudo systemctl start meridian)"; fi

echo "== 7/7 daily database backup 02:30 IST (keeps 14 days in ~/backups)"
sudo systemctl enable --now cron
printf '%s\n' '#!/bin/sh' "[ -f $APP/app.db ] || exit 0" "mkdir -p $HOME/backups" \
  "sqlite3 $APP/app.db \".backup $HOME/backups/app-\$(date +%Y%m%d).db\"" \
  "find $HOME/backups -name 'app-*.db' -mtime +14 -delete" > "$HOME/backup-db.sh"
chmod +x "$HOME/backup-db.sh"
( crontab -l 2>/dev/null | grep -v meridian-backup ; echo "30 2 * * * $HOME/backup-db.sh # meridian-backup" ) | crontab -

echo
echo "Done. Next:"
echo "  1. nano $APP/.env      (fill in admin / SMTP / Telegram values)"
echo "  2. copy app.db from the PC into $APP/   then: sudo systemctl restart meridian"
echo "  3. check:  systemctl status meridian   |   journalctl -u meridian -f   |   curl -s localhost/api/health || curl -sI localhost/"
