#!/bin/bash
# 主机：从服务器暂存区拉取 Mac mini 的采集结果
# 在 build_all_json.py 之前运行，或由 run_workflow.py 自动调用
#
# 用法：bash pull_from_mac_mini.sh
#       bash pull_from_mac_mini.sh --check-only  (只检查是否有新数据，不拉取)

set -e

SERVER="admin@lattehncs.xyz"
SYNC_BASE="~/latte_sync"
PROJECT_ROOT="$(cd "$(dirname "$0")" && pwd)"
LOG_FILE="$PROJECT_ROOT/logs/pull_from_mac_mini.log"
CHECK_ONLY=0

mkdir -p "$PROJECT_ROOT/logs"

for arg in "$@"; do
    [ "$arg" = "--check-only" ] && CHECK_ONLY=1
done

log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $1" | tee -a "$LOG_FILE"
}

# ── 检查服务器上是否有新数据 ───────────────────────────────────────
LAST_SYNC=$(ssh "$SERVER" "cat $SYNC_BASE/last_sync.txt 2>/dev/null || echo '尚无同步记录'")
log "服务器暂存区状态: $LAST_SYNC"

if [ "$CHECK_ONLY" -eq 1 ]; then
    echo "$LAST_SYNC"
    exit 0
fi

# ── 拉取 WJX 数据 ─────────────────────────────────────────────────
log "拉取 WJX 数据..."
rsync -avz \
    "$SERVER:$SYNC_BASE/wjx_data/data/" \
    "$PROJECT_ROOT/wjx_data_tool/data/" >> "$LOG_FILE" 2>&1
log "WJX 数据已拉取"

# ── 拉取课时数据 ──────────────────────────────────────────────────
log "拉取课时数据..."
rsync -avz \
    "$SERVER:$SYNC_BASE/course_hours/" \
    "$PROJECT_ROOT/course_hours_fetch/output/" >> "$LOG_FILE" 2>&1
log "课时数据已拉取"

log "同步完成，可运行 build_all_json.py"
