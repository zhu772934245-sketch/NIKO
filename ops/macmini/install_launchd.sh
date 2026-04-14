#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OPS_HOME="$HOME/latte_ops"
PLIST_SRC="$SCRIPT_DIR/com.latte.daily-workflow.plist"
RUNNER_SRC="$SCRIPT_DIR/run_daily_workflow.sh"
PLIST_DEST="$HOME/Library/LaunchAgents/com.latte.daily-workflow.plist"
RUNNER_DEST="$OPS_HOME/run_daily_workflow.sh"

mkdir -p "$HOME/Library/LaunchAgents"
mkdir -p "$OPS_HOME/logs"

cp "$RUNNER_SRC" "$RUNNER_DEST"
sed "s#__HOME__#$HOME#g" "$PLIST_SRC" > "$PLIST_DEST"
chmod 644 "$PLIST_DEST"
chmod +x "$RUNNER_DEST"

launchctl unload "$PLIST_DEST" >/dev/null 2>&1 || true
launchctl load "$PLIST_DEST"
launchctl kickstart -k "gui/$(id -u)/com.latte.daily-workflow" >/dev/null 2>&1 || true

echo "[launchd] Installed: $PLIST_DEST"
echo "[launchd] Runner: $RUNNER_DEST"
launchctl list | grep "com.latte.daily-workflow" || true
