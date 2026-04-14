from __future__ import annotations

import csv
import json
import shutil
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path


import sys
BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
sys.path.insert(0, str(PROJECT_ROOT))
OUTPUT_DIR = BASE_DIR / "output"
CLOUD_DATA_DIR = PROJECT_ROOT / "cloud" / "data"
ARCHIVE_DIR = CLOUD_DATA_DIR / "archive"

from coach_config import normalize_coach as normalize_coach_name, STORES, MONTHLY_HOURS_TARGETS, completion_rate

TARGET_JSON = CLOUD_DATA_DIR / "staff-admin-course-hours.json"
TARGET_CSV = CLOUD_DATA_DIR / "staff-admin-course-hours.csv"
TARGET_READABLE_CSV = CLOUD_DATA_DIR / "课时查阅版.csv"
TARGET_DATE = date.today()

STORE_PRIVATE = "LATTE拿铁私教健身"
STORE_ART = "LATTE 运动艺术空间"


def latest_csv(pattern: str) -> Path:
    matches = sorted(OUTPUT_DIR.glob(pattern))
    if not matches:
        raise FileNotFoundError(f"未找到匹配文件: {pattern}")
    return matches[-1]


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def parse_course_date(value: str | None) -> date | None:
    if not value:
        return None
    text = str(value).strip()
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        pass
    try:
        month_day = text.split(" ", 1)[0]
        month_text, day_text = month_day.split("-", 1)
        return date(TARGET_DATE.year, int(month_text), int(day_text))
    except (ValueError, TypeError):
        pass
    return None


def to_int(value: str | None) -> int:
    if not value:
        return 0
    return int(str(value).strip())


def keep_current_and_future_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    filtered_rows: list[dict[str, str]] = []
    for row in rows:
        row_date = parse_course_date(row.get("统计周期")) or parse_course_date(row.get("上课时间"))
        if row_date is not None and row_date >= TARGET_DATE:
            filtered_rows.append(row)
    return filtered_rows


def latest_display_day(rows: list[dict[str, str]]) -> date | None:
    dates = [
        row_date
        for row in rows
        if (row_date := parse_course_date(row.get("统计周期")) or parse_course_date(row.get("上课时间"))) is not None
        and row_date <= TARGET_DATE
    ]
    return max(dates) if dates else None


def keep_display_day_rows(rows: list[dict[str, str]], display_day: date | None) -> list[dict[str, str]]:
    if display_day is None:
        return []
    filtered_rows: list[dict[str, str]] = []
    for row in rows:
        row_date = parse_course_date(row.get("统计周期")) or parse_course_date(row.get("上课时间"))
        if row_date == display_day:
            filtered_rows.append(row)
    return filtered_rows


def keep_current_month_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """只保留本月且 <= 目标日期的记录（排除未来预约课）。"""
    filtered_rows: list[dict[str, str]] = []
    for row in rows:
        row_date = parse_course_date(row.get("统计周期")) or parse_course_date(row.get("上课时间"))
        if row_date is None:
            continue
        if row_date.year != TARGET_DATE.year or row_date.month != TARGET_DATE.month:
            continue
        if row_date > TARGET_DATE:          # 未来预约课，跳过
            continue
        filtered_rows.append(row)
    return filtered_rows


def build_summary_from_detail_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    grouped: dict[tuple[str, str], dict[str, object]] = {}
    members_by_group: dict[tuple[str, str], set[str]] = defaultdict(set)

    for row in rows:
        coach = normalize_coach_name(row["教练"])
        key = (row["门店名称"], coach)
        if key not in grouped:
            grouped[key] = {
                "门店名称": row["门店名称"],
                "教练": coach,
                "课时数": 0,
                "上课人数": 0,
            }
        grouped[key]["课时数"] = int(grouped[key]["课时数"]) + 1
        member_name = str(row.get("会员名", "")).strip()
        if member_name:
            members_by_group[key].add(member_name)

    for key, summary in grouped.items():
        summary["上课人数"] = len(members_by_group[key])

    return [
        {
            "门店名称": str(item["门店名称"]),
            "教练": str(item["教练"]),
            "课时数": str(item["课时数"]),
            "上课人数": str(item["上课人数"]),
        }
        for item in grouped.values()
    ]


def sum_course_hours(rows: list[dict[str, str]], store_name: str | None = None) -> int:
    target_rows = rows if store_name is None else [row for row in rows if row["门店名称"] == store_name]
    return sum(to_int(row["课时数"]) for row in target_rows)


def top_coach(rows: list[dict[str, str]]) -> str:
    if not rows:
        return ""
    best = max(
        rows,
        key=lambda row: (to_int(row["课时数"]), to_int(row.get("上课人数")), row["教练"]),
    )
    return best["教练"]


def build_session_rank(month_rows: list[dict[str, str]]) -> list[list[object]]:
    sorted_rows = sorted(
        month_rows,
        key=lambda row: (-to_int(row["课时数"]), -to_int(row.get("上课人数")), row["教练"]),
    )
    return [
        [row["教练"], row["门店名称"], to_int(row["课时数"]), to_int(row.get("上课人数"))]
        for row in sorted_rows
    ]


def build_coach_daily_breakdown(today_rows: list[dict[str, str]], display_date: date | None) -> list[list[object]]:
    date_text = display_date.strftime("%Y-%m-%d") if display_date else ""
    sorted_rows = sorted(
        today_rows,
        key=lambda row: (row["门店名称"], row["教练"]),
    )
    return [
        [
            date_text,
            row["门店名称"],
            row["教练"],
            to_int(row["课时数"]),
            to_int(row.get("上课人数")),
        ]
        for row in sorted_rows
    ]


def build_payload(today_rows: list[dict[str, str]], month_rows: list[dict[str, str]], display_date: date | None) -> dict[str, object]:
    stores: dict[str, object] = {}
    for store in STORES:
        month_hours = sum_course_hours(month_rows, store)
        target = MONTHLY_HOURS_TARGETS.get(store, 0)
        stores[store] = {
            "today_hours": sum_course_hours(today_rows, store),
            "month_hours": month_hours,
            "month_target_hours": target,
            "month_completion_rate": completion_rate(month_hours, target),
        }
    return {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "display_date": display_date.strftime("%Y-%m-%d") if display_date else "",
        "today_total_hours": sum_course_hours(today_rows),
        "month_total_hours": sum_course_hours(month_rows),
        "today_best_coach": top_coach(today_rows),
        "stores": stores,
        "coach_daily_breakdown": build_coach_daily_breakdown(today_rows, display_date),
        "session_rank": build_session_rank(month_rows),
    }


def write_local_csv(payload: dict[str, object]) -> None:
    rows: list[list[object]] = [
        ["类型", "名称", "门店", "数值", "附加值"],
        ["概览", "更新时间", "", payload["updated_at"], ""],
        ["概览", "今日总课时", "", payload["today_total_hours"], ""],
        ["概览", "本月总课时", "", payload["month_total_hours"], ""],
        ["概览", "今日最佳教练", "", payload["today_best_coach"], ""],
    ]

    stores = payload.get("stores", {})
    if isinstance(stores, dict):
        for store_name, store_data in stores.items():
            if not isinstance(store_data, dict):
                continue
            rows.append(["门店", "今日课时", store_name, store_data.get("today_hours", 0), ""])
            rows.append(["门店", "本月课时", store_name, store_data.get("month_hours", 0), ""])

    session_rank = payload.get("session_rank", [])
    if isinstance(session_rank, list):
        for item in session_rank:
            if not isinstance(item, list) or len(item) < 4:
                continue
            rows.append(["教练排行", item[0], item[1], item[2], item[3]])

    coach_daily_breakdown = payload.get("coach_daily_breakdown", [])
    if isinstance(coach_daily_breakdown, list):
        for item in coach_daily_breakdown:
            if not isinstance(item, list) or len(item) < 5:
                continue
            rows.append(["每日教练", item[2], item[1], item[3], item[4]])

    with TARGET_CSV.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerows(rows)


def write_readable_csv(payload: dict[str, object]) -> None:
    rows: list[list[object]] = [
        ["课时总览"],
        ["更新时间", payload["updated_at"]],
        ["今日总课时", payload["today_total_hours"]],
        ["本月总课时", payload["month_total_hours"]],
        ["今日最佳教练", payload["today_best_coach"]],
        [],
        ["门店汇总"],
        ["门店名称", "今日课时", "本月课时"],
    ]

    stores = payload.get("stores", {})
    if isinstance(stores, dict):
        for store_name, store_data in stores.items():
            if not isinstance(store_data, dict):
                continue
            rows.append(
                [
                    store_name,
                    store_data.get("today_hours", 0),
                    store_data.get("month_hours", 0),
                ]
            )

    rows.extend(
        [
            [],
            ["每日教练课时"],
            ["日期", "门店名称", "教练", "课时数", "上课人数"],
        ]
    )

    coach_daily_breakdown = payload.get("coach_daily_breakdown", [])
    if isinstance(coach_daily_breakdown, list):
        rows.extend(
            item
            for item in coach_daily_breakdown
            if isinstance(item, list) and len(item) >= 5
        )

    rows.extend(
        [
            [],
            ["教练排行"],
            ["排名", "教练", "门店名称", "本月课时", "上课人数"],
        ]
    )

    session_rank = payload.get("session_rank", [])
    if isinstance(session_rank, list):
        for index, item in enumerate(session_rank, start=1):
            if not isinstance(item, list) or len(item) < 4:
                continue
            rows.append([index, item[0], item[1], item[2], item[3]])

    with TARGET_READABLE_CSV.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerows(rows)


def archive_monthly_files() -> None:
    month_key = TARGET_DATE.strftime("%Y-%m")
    archive_month_dir = ARCHIVE_DIR / month_key
    archive_month_dir.mkdir(parents=True, exist_ok=True)

    archive_targets = {
        TARGET_JSON: archive_month_dir / f"staff-admin-course-hours-{month_key}.json",
        TARGET_CSV: archive_month_dir / f"staff-admin-course-hours-{month_key}.csv",
        TARGET_READABLE_CSV: archive_month_dir / f"课时查阅版-{month_key}.csv",
    }

    for source_path, target_path in archive_targets.items():
        shutil.copyfile(source_path, target_path)


def main() -> None:
    today_csv = latest_csv("sessions_detail_today_*.csv")
    month_csv = latest_csv("sessions_detail_month_*.csv")
    raw_today_rows = read_csv(today_csv)
    display_date = latest_display_day(raw_today_rows)
    today_rows = keep_display_day_rows(raw_today_rows, display_date)
    month_rows = keep_current_month_rows(read_csv(month_csv))
    if not month_rows:
        month_rows = list(today_rows)
    today_summary_rows = build_summary_from_detail_rows(today_rows)
    month_summary_rows = build_summary_from_detail_rows(month_rows)
    payload = build_payload(today_summary_rows, month_summary_rows, display_date)

    CLOUD_DATA_DIR.mkdir(parents=True, exist_ok=True)
    TARGET_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    write_local_csv(payload)
    write_readable_csv(payload)
    archive_monthly_files()
    print(f"[输出] {TARGET_JSON}")


if __name__ == "__main__":
    main()
