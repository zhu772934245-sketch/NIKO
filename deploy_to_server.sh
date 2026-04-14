#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

SERVER="admin@lattehncs.xyz"
REMOTE_DIR="/var/www/company-site"

echo "[deploy] Ensure remote directories..."
ssh "$SERVER" "mkdir -p $REMOTE_DIR/data $REMOTE_DIR/reports"

echo "[deploy] Upload JSON data..."
scp cloud/data/staff-revenue.json "$SERVER:$REMOTE_DIR/data/"
scp cloud/data/staff-resources.json "$SERVER:$REMOTE_DIR/data/"
scp cloud/data/staff-admin-course-hours.json "$SERVER:$REMOTE_DIR/data/"
scp cloud/data/staff-aggregates.json "$SERVER:$REMOTE_DIR/data/"
if [[ -f cloud/data/workflow-status.json ]]; then
  scp cloud/data/workflow-status.json "$SERVER:$REMOTE_DIR/data/"
fi
if [[ -f cloud/data/workflow-latest.log ]]; then
  scp cloud/data/workflow-latest.log "$SERVER:$REMOTE_DIR/data/"
fi

echo "[deploy] Upload staff pages..."
scp cloud/staff-admin.html "$SERVER:$REMOTE_DIR/"
scp cloud/staff-resources.html "$SERVER:$REMOTE_DIR/"
scp cloud/staff-daily-all.html "$SERVER:$REMOTE_DIR/"
scp cloud/staff-home.html "$SERVER:$REMOTE_DIR/"
scp cloud/staff-login.html "$SERVER:$REMOTE_DIR/"
scp cloud/workflow-monitor.html "$SERVER:$REMOTE_DIR/"

echo "[deploy] Upload report pages..."
shopt -s nullglob
report_files=(cloud/reports/*.html)
if (( ${#report_files[@]} > 0 )); then
  scp "${report_files[@]}" "$SERVER:$REMOTE_DIR/reports/"
else
  echo "[deploy] No cloud/reports HTML files, skipped."
fi
shopt -u nullglob

echo "[deploy] Backup online site to local machine..."
python backup_online_site.py --reason deploy

echo "[deploy] Done."
