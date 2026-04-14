#!/usr/bin/env bash
set -euo pipefail

# Usage:
#   REPO_URL=git@github.com:YOUR_ORG/YOUR_REPO.git bash ops/macmini/bootstrap_shared_repo.sh
# Optional:
#   TARGET_DIR=/var/root/ai_worker
#   BACKUP_DIR=/var/root/ai_worker_backup_$(date +%Y%m%d_%H%M%S)

TARGET_DIR="${TARGET_DIR:-/var/root/ai_worker}"
BACKUP_DIR="${BACKUP_DIR:-/var/root/ai_worker_backup_$(date +%Y%m%d_%H%M%S)}"
REPO_URL="${REPO_URL:-}"
BRANCH="${BRANCH:-main}"

if [[ -z "$REPO_URL" ]]; then
  echo "[ERROR] REPO_URL is required."
  echo "Example:"
  echo "  REPO_URL=git@github.com:YOUR_ORG/YOUR_REPO.git bash ops/macmini/bootstrap_shared_repo.sh"
  exit 1
fi

echo "[1/5] Backing up existing directory..."
if [[ -d "$TARGET_DIR" ]]; then
  cp -a "$TARGET_DIR" "$BACKUP_DIR"
  echo "Backup created: $BACKUP_DIR"
else
  mkdir -p "$TARGET_DIR"
fi

echo "[2/5] Replacing target with Git clone..."
rm -rf "$TARGET_DIR"
git clone --branch "$BRANCH" "$REPO_URL" "$TARGET_DIR"

echo "[3/5] Preserving machine-local runtime folders if backup contains them..."
for d in browser_data logs venv; do
  if [[ -d "$BACKUP_DIR/$d" && ! -e "$TARGET_DIR/$d" ]]; then
    cp -a "$BACKUP_DIR/$d" "$TARGET_DIR/$d"
    echo "Restored local dir: $d"
  fi
done

echo "[4/5] Git sanity check..."
git -C "$TARGET_DIR" status --short --branch
git -C "$TARGET_DIR" remote -v

echo "[5/5] Done."
echo "Next:"
echo "  - Verify scripts under $TARGET_DIR"
echo "  - Re-enable cron/launchd jobs if needed"

