#!/usr/bin/env bash
set -euo pipefail

HOME_DIR="${HOME:-/Users/niko}"
LOG_DIR="$HOME_DIR/latte_ops/logs"
mkdir -p "$LOG_DIR"

STAMP="$(date +%Y%m%d_%H%M%S)"
LOG_FILE="$LOG_DIR/sync_to_server_$STAMP.log"

{
  echo "[sync] started at $(date '+%Y-%m-%d %H:%M:%S')"
  "$HOME_DIR/sync_to_server.sh"
  echo "[sync] finished at $(date '+%Y-%m-%d %H:%M:%S')"
} >>"$LOG_FILE" 2>&1
