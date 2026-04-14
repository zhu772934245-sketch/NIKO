#!/usr/bin/env bash
set -euo pipefail

WINDOWS_HOST="Administrator@192.168.0.105"
SERVER="admin@lattehncs.xyz"
REMOTE_DIR="/var/www/company-site"
TMP_DIR="/tmp/latte_publish"

rm -rf "$TMP_DIR"
mkdir -p "$TMP_DIR/data" "$TMP_DIR/reports"

log() {
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"
}

pull_file() {
  local src="$1"
  local dst="$2"
  scp "$WINDOWS_HOST:$src" "$dst"
}

pull_optional_file() {
  local src="$1"
  local dst="$2"
  if ! scp "$WINDOWS_HOST:$src" "$dst"; then
    log "Optional file missing: $src"
  fi
}

log "Pulling publish files from Windows host"

pull_file "C:/ai_worker/cloud/data/staff-revenue.json" "$TMP_DIR/data/"
pull_file "C:/ai_worker/cloud/data/staff-resources.json" "$TMP_DIR/data/"
pull_file "C:/ai_worker/cloud/data/staff-admin-course-hours.json" "$TMP_DIR/data/"
pull_file "C:/ai_worker/cloud/data/staff-aggregates.json" "$TMP_DIR/data/"
pull_optional_file "C:/ai_worker/cloud/data/workflow-status.json" "$TMP_DIR/data/"
pull_optional_file "C:/ai_worker/cloud/data/workflow-latest.log" "$TMP_DIR/data/"

pull_file "C:/ai_worker/cloud/staff-admin.html" "$TMP_DIR/"
pull_file "C:/ai_worker/cloud/staff-resources.html" "$TMP_DIR/"
pull_file "C:/ai_worker/cloud/staff-daily-all.html" "$TMP_DIR/"
pull_file "C:/ai_worker/cloud/staff-home.html" "$TMP_DIR/"
pull_file "C:/ai_worker/cloud/staff-login.html" "$TMP_DIR/"
pull_file "C:/ai_worker/cloud/workflow-monitor.html" "$TMP_DIR/"

if scp "$WINDOWS_HOST:C:/ai_worker/cloud/reports/*.html" "$TMP_DIR/reports/"; then
  HAS_REPORTS=1
else
  HAS_REPORTS=0
  log "No reports/*.html pulled; skipping report upload"
fi

log "Uploading publish files to server"
ssh "$SERVER" "mkdir -p '$REMOTE_DIR/data' '$REMOTE_DIR/reports'"
scp "$TMP_DIR/data/"* "$SERVER:$REMOTE_DIR/data/"
scp "$TMP_DIR/"*.html "$SERVER:$REMOTE_DIR/"

if [ "$HAS_REPORTS" = "1" ] && ls "$TMP_DIR/reports/"*.html >/dev/null 2>&1; then
  scp "$TMP_DIR/reports/"*.html "$SERVER:$REMOTE_DIR/reports/"
fi

log "Sync complete"
