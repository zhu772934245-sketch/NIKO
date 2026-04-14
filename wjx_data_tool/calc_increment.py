from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from .config import INCREMENT_DIR, INCREMENT_HEADERS, SNAPSHOT_DIR, SNAPSHOT_HEADERS
from .excel_utils import overwrite_rows, read_rows
from .logger import get_logger


logger = get_logger("wjx_calc_increment")


def _snapshot_file(target_date: datetime) -> Path:
    return SNAPSHOT_DIR / f"questionnaire_daily_snapshot_{target_date.strftime('%Y-%m-%d')}.xlsx"


def _increment_file(target_date: datetime) -> Path:
    return INCREMENT_DIR / f"questionnaire_daily_increment_{target_date.strftime('%Y-%m-%d')}.xlsx"


def calculate_increment(target_date: datetime | None = None) -> Path:
    target_date = target_date or datetime.now()
    today_file = _snapshot_file(target_date)
    yesterday_file = _snapshot_file(target_date - timedelta(days=1))
    output_file = _increment_file(target_date)

    today_rows = read_rows(today_file)
    if not today_rows:
        raise FileNotFoundError(f"今日快照不存在或为空: {today_file}")

    yesterday_rows = read_rows(yesterday_file)
    yesterday_map = {}
    for row in yesterday_rows:
        key = row.get("问卷ID") or row.get("问卷名称")
        if key:
            yesterday_map[str(key)] = row

    result_rows = []
    for row in today_rows:
        key = row.get("问卷ID") or row.get("问卷名称")
        prev_row = yesterday_map.get(str(key), {})
        prev_count = int(prev_row.get("当前答卷总数") or 0)
        current_count = int(row.get("当前答卷总数") or 0)
        result_rows.append([
            row.get("日期"),
            row.get("问卷名称"),
            row.get("问卷ID"),
            prev_count,
            current_count,
            current_count - prev_count,
            row.get("状态"),
            row.get("页面更新时间"),
            row.get("抓取时间"),
        ])

    overwrite_rows(output_file, INCREMENT_HEADERS, result_rows, sheet_name="每日新增")
    logger.info("新增量计算完成: %s, 共 %s 条", output_file, len(result_rows))
    return output_file
