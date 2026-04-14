#!/bin/bash
# Mac mini 常驻采集 + 自动回传脚本
# 职责：WJX + IWOD 采集，推送到服务器暂存，通知主机重建
#
# 部署方式：
#   1. 将整个 ai_worker 目录同步到 Mac mini（路径建议 ~/ai_worker）
#   2. 安装依赖：pip install -r requirements.txt && playwright install chromium
#   3. 分别登录 WJX 和 IWOD 一次（browser session 会持久化）
#   4. 将本文件加入 crontab（参考 crontab.txt）

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
PYTHON="$PROJECT_ROOT/venv/bin/python"
LOG_DIR="$PROJECT_ROOT/logs"
LOG_FILE="$LOG_DIR/mac_mini_collect_$(date +%Y%m%d).log"
SERVER="admin@lattehncs.xyz"
SYNC_BASE="latte_sync"

mkdir -p "$LOG_DIR"

log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $1" | tee -a "$LOG_FILE"
}

export HEADLESS=1

log "===== Mac mini 采集任务开始 ====="

# ── 1. 问卷星采集 ──────────────────────────────────────────────────
log "[WJX] 开始采集..."
cd "$PROJECT_ROOT"
if "$PYTHON" -m wjx_data_tool.main all >> "$LOG_FILE" 2>&1; then
    log "[WJX] 采集完成"
    WJX_OK=1
else
    log "[WJX] 采集失败，跳过此次同步"
    WJX_OK=0
fi

# ── 2. IWOD 课时采集 ───────────────────────────────────────────────
log "[IWOD] 开始采集今日课时..."
if "$PYTHON" course_hours_fetch/iwod_fetch_sessions.py --period today >> "$LOG_FILE" 2>&1 && \
   "$PYTHON" course_hours_fetch/iwod_fetch_sessions.py --period month >> "$LOG_FILE" 2>&1 && \
   "$PYTHON" course_hours_fetch/build_staff_admin_course_json.py >> "$LOG_FILE" 2>&1; then
    log "[IWOD] 采集完成"
    IWOD_OK=1
else
    log "[IWOD] 采集失败，跳过此次同步"
    IWOD_OK=0
fi

# ── 3. 推送到服务器暂存区 ──────────────────────────────────────────
if [ "$WJX_OK" -eq 1 ]; then
    log "[SYNC] 推送 WJX 数据到服务器..."
    /usr/bin/rsync -avz --delete \
        "$PROJECT_ROOT/wjx_data_tool/data/" \
        "$SERVER:$SYNC_BASE/wjx_data/data/" >> "$LOG_FILE" 2>&1
    log "[SYNC] WJX 数据已推送"
fi

if [ "$IWOD_OK" -eq 1 ]; then
    log "[SYNC] 推送课时数据到服务器..."
    /usr/bin/rsync -avz --delete \
        "$PROJECT_ROOT/course_hours_fetch/output/" \
        "$SERVER:$SYNC_BASE/course_hours/" >> "$LOG_FILE" 2>&1
    log "[SYNC] 课时数据已推送"
fi

# ── 4. 写入时间戳（主机据此判断是否有新数据）──────────────────────
if [ "$WJX_OK" -eq 1 ] || [ "$IWOD_OK" -eq 1 ]; then
    ssh "$SERVER" "date '+%Y-%m-%d %H:%M:%S' > $SYNC_BASE/last_sync.txt && \
                   echo 'wjx=$WJX_OK iwod=$IWOD_OK' >> $SYNC_BASE/last_sync.txt"
    log "[SYNC] 时间戳已更新"
fi

log "===== 采集任务结束 ====="
