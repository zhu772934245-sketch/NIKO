"""
统一数据构建入口
整合三条线数据 → 生成网页所需的三个 JSON 文件 + 补全 details 明细表

使用方式: python build_all_json.py
"""
from __future__ import annotations

import csv
import json
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

from business_date import infer_business_date

PROJECT_ROOT = Path(__file__).resolve().parent
CLOUD_DATA_DIR = PROJECT_ROOT / "cloud" / "data"
MIN_STORE_TARGETS = {
    "LATTE拿铁私教健身": 90000.0,
    "LATTE 运动艺术空间": 80000.0,
}

# 支持 --date YYYY-MM-DD 指定目标日期（默认今天）
_date_arg = next((sys.argv[i+1] for i, a in enumerate(sys.argv) if a == "--date" and i+1 < len(sys.argv)), None)
_target_date = date.fromisoformat(_date_arg) if _date_arg else date.today()
TODAY_KEY = _target_date.strftime("%Y-%m-%d")
MONTH_KEY = _target_date.strftime("%Y-%m")

sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "course_hours_fetch"))

from coach_config import STORES, normalize_coach, normalize_store, completion_rate
from coach_config import MONTHLY_REVENUE_TARGETS, MONTHLY_HOURS_TARGETS
from monthly_target_extractor import extract_target_entries, summarize_targets


def _log(msg: str) -> None:
    print(f"[build_all] {msg}")


# ──────────────────────────────────────────────
# Step 1: 运行三个独立 builder
# ──────────────────────────────────────────────

def run_builders() -> None:
    import importlib

    _log("运行 build_staff_revenue_json ...")
    import build_staff_revenue_json as rev_builder
    importlib.reload(rev_builder)
    rev_builder.main()

    _log("运行 build_staff_resources_json ...")
    import wjx_data_tool.build_staff_resources_json_v2 as res_builder
    importlib.reload(res_builder)
    res_builder.main()

    _log("运行 build_staff_admin_course_json ...")
    import build_staff_admin_course_json as hrs_builder
    importlib.reload(hrs_builder)
    hrs_builder.main()


# ──────────────────────────────────────────────
# Step 2: 读取已生成的 JSON
# ──────────────────────────────────────────────

def load_json(name: str) -> dict:
    path = CLOUD_DATA_DIR / name
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def read_task_rows() -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    seen_keys: set[tuple[tuple[str, str], ...]] = set()
    task_paths = sorted(
        path for path in (PROJECT_ROOT / "output").glob("daily_tasks_*.xlsx")
        if ".before_" not in path.name and ".backup" not in path.name
    )
    for path in task_paths:
        from openpyxl import load_workbook

        workbook = load_workbook(path, data_only=True, read_only=True)
        sheet = workbook.active
        values = list(sheet.iter_rows(values_only=True))
        if not values:
            continue
        headers = [str(cell).strip() if cell is not None else "" for cell in values[0]]
        for raw_row in values[1:]:
            if not raw_row or not any(value is not None and str(value).strip() for value in raw_row):
                continue
            row = {
                headers[index]: ("" if raw_row[index] is None else str(raw_row[index]).strip())
                for index in range(min(len(headers), len(raw_row)))
                if headers[index]
            }
            key = tuple(sorted(row.items()))
            if key in seen_keys:
                continue
            seen_keys.add(key)
            rows.append(row)
    return rows


def build_task_date_anomaly_report(task_rows: list[dict[str, str]]) -> dict[str, object]:
    anomalies: list[dict[str, str]] = []
    for row in task_rows:
        process_date = str(row.get("日期") or "").strip()
        raw_text = str(row.get("原始文字") or "")
        business_date = (
            str(row.get("业务日期") or "").strip()
            or infer_business_date(process_date, raw_text, fallback_year=_target_date.year)
        )
        inferred_date = infer_business_date(process_date, raw_text, fallback_year=_target_date.year)
        if business_date and process_date and business_date != process_date:
            anomalies.append(
                {
                    "process_date": process_date,
                    "business_date": business_date,
                    "inferred_date": inferred_date,
                    "store": str(row.get("店铺") or ""),
                    "coach": str(row.get("教练") or ""),
                    "member": str(row.get("会员") or ""),
                    "action": str(row.get("动作") or ""),
                    "source": str(row.get("来源") or ""),
                    "card_name": str(row.get("卡名") or ""),
                    "amount": str(row.get("金额") or ""),
                    "reason": "处理日期与业务日期不一致，统计以业务日期为准",
                }
            )

    report = {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "count": len(anomalies),
        "items": anomalies,
    }
    out_path = CLOUD_DATA_DIR / "task-date-anomalies.json"
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def week_bounds(target: date | None = None) -> tuple[date, date]:
    current = target or date.today()
    monday = current - timedelta(days=current.weekday())
    sunday = monday + timedelta(days=6)
    return monday, sunday


def parse_ymd_date(text: str | None) -> date | None:
    value = (text or "").strip()
    if not value:
        return None
    try:
        return datetime.strptime(value[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def is_in_week(value: str | None, week_start: date, week_end: date) -> bool:
    parsed = parse_ymd_date(value)
    return parsed is not None and week_start <= parsed <= week_end


def build_weekly_summary() -> dict[str, object]:
    week_start, week_end = week_bounds()

    import build_staff_revenue_json as revenue_builder
    import build_staff_admin_course_json as hours_builder
    import wjx_data_tool.build_staff_resources_json_v2 as resources_builder

    month_resource_records = resources_builder.monthly_records()
    month_task_records = resources_builder.monthly_task_records()
    full_resource_records = resources_builder.supplement_monthly_records(month_resource_records, month_task_records)
    full_resource_records = resources_builder.enrich_monthly_records(full_resource_records, month_task_records)
    weekly_resources = [
        record for record in full_resource_records
        if is_in_week(str(record.get("created_at") or ""), week_start, week_end)
    ]

    revenue_records = [
        record for record in revenue_builder.revenue_records()
        if is_in_week(str(record.get("date") or ""), week_start, week_end)
    ]

    week_hours_rows: list[dict[str, str]] = []
    month_csv = Path(PROJECT_ROOT / "course_hours_fetch" / "output" / f"sessions_detail_month_{MONTH_KEY}.csv")
    if month_csv.exists():
        with month_csv.open("r", encoding="utf-8-sig", newline="") as file:
            for row in csv.DictReader(file):
                row_date = hours_builder.parse_course_date(row.get("上课时间"))
                if row_date is not None and week_start <= row_date <= week_end:
                    week_hours_rows.append(row)

    resource_by_store: dict[str, list[dict[str, object]]] = defaultdict(list)
    revenue_by_store: dict[str, list[dict[str, object]]] = defaultdict(list)
    hours_by_store: dict[str, int] = defaultdict(int)

    for record in weekly_resources:
        resource_by_store[str(record["store_name"])].append(record)
    for record in revenue_records:
        revenue_by_store[str(record["store_name"])].append(record)
    for row in week_hours_rows:
        hours_by_store[normalize_store(row.get("门店名称", ""))] += 1

    split_rows: list[list[str]] = []
    for store in STORES:
        store_resources = resource_by_store.get(store, [])
        store_revenue = revenue_by_store.get(store, [])
        split_rows.append(
            [
                store,
                str(len(store_resources)),
                str(sum(1 for record in store_resources if record.get("arrived") == "已到店")),
                str(len(store_revenue)),
                f"RMB {sum(float(record.get('amount') or 0) for record in store_revenue):,.0f}",
                str(hours_by_store.get(store, 0)),
            ]
        )

    return {
        "week_range": f"{week_start.strftime('%Y-%m-%d')} ~ {week_end.strftime('%Y-%m-%d')}",
        "summary": [
            ["本周新增资源", str(len(weekly_resources)), "周一到周日", ""],
            ["本周到店人数", str(sum(1 for record in weekly_resources if record.get("arrived") == "已到店")), "体验课/开卡识别", ""],
            ["本周成交人数", str(len(revenue_records)), "图片识别录入", ""],
            ["本周总业绩", f"RMB {sum(float(record.get('amount') or 0) for record in revenue_records):,.0f}", "自然周累计", ""],
            ["本周总课时", str(len(week_hours_rows)), "课时明细累计", ""],
        ],
        "split": split_rows,
    }


def read_month_hours_rows() -> list[dict[str, str]]:
    """读取本月课时明细，只保留上课时间 <= 目标日期的记录（排除未来预约）。"""
    import build_staff_admin_course_json as hours_builder

    month_csv = Path(PROJECT_ROOT / "course_hours_fetch" / "output" / f"sessions_detail_month_{MONTH_KEY}.csv")
    if not month_csv.exists():
        return []

    cutoff = _target_date  # 只算到目标日期，不含未来预约
    rows: list[dict[str, str]] = []
    with month_csv.open("r", encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            row_date = hours_builder.parse_course_date(row.get("上课时间"))
            if row_date is None:
                continue
            if row_date.strftime("%Y-%m") != MONTH_KEY:
                continue
            if row_date > cutoff:          # 未来预约，跳过
                continue
            rows.append(row)
    return rows


def build_hours_by_coach_for_date(target_date: str, month_rows: list[dict[str, str]]) -> dict[tuple[str, str], int]:
    import build_staff_admin_course_json as hours_builder

    result: dict[tuple[str, str], int] = defaultdict(int)
    for row in month_rows:
        row_date = hours_builder.parse_course_date(row.get("上课时间"))
        if row_date is None or row_date.strftime("%Y-%m-%d") != target_date:
            continue
        coach = normalize_coach(row.get("教练", ""))
        store = normalize_store(row.get("门店名称", ""))
        if coach and store:
            result[(coach, store)] += 1
    return dict(result)


def build_daily_history(
    revenue: dict,
    resources: dict,
    hours: dict,
    existing_history: dict | None = None,
) -> dict[str, object]:
    import build_staff_revenue_json as revenue_builder
    import wjx_data_tool.build_staff_resources_json_v2 as resources_builder

    revenue_records = revenue_builder.revenue_records()
    month_hours_rows = read_month_hours_rows()

    available_dates: set[str] = set()
    for record in revenue_records:
        record_date = str(record.get("date") or "").strip()
        if record_date.startswith(MONTH_KEY):
            available_dates.add(record_date)
    for row in month_hours_rows:
        row_date = str(row.get("上课时间") or "").strip()[:10]
        if row_date.startswith(MONTH_KEY):
            available_dates.add(row_date)
    display_date = str(hours.get("display_date") or "").strip()
    if display_date:
        available_dates.add(display_date)
    for store_path in resources_builder.DAILY_SOURCE_FILES.values():
        for row in resources_builder.read_sheet_rows(store_path):
            row_date = str(row.get("日期") or "").strip()
            if row_date.startswith(MONTH_KEY):
                available_dates.add(row_date)

    by_date: dict[str, object] = {}
    month_revenue_total = float(revenue.get("month_total_revenue") or 0)
    month_hours_total = int(hours.get("month_total_hours") or 0)
    month_resources_total = int(resources.get("admin", {}).get("month_total") or 0)

    for target_date in sorted(available_dates):
        day_resources = resources_builder.daily_records_for_date(target_date)
        day_revenue = [record for record in revenue_records if str(record.get("date") or "") == target_date]
        day_hours_by_coach = build_hours_by_coach_for_date(target_date, month_hours_rows)
        if target_date == display_date:
            for key, hours_count in build_today_hours_by_coach().items():
                day_hours_by_coach[key] = max(day_hours_by_coach.get(key, 0), hours_count)
        day_resources_by_coach: dict[tuple[str, str], int] = defaultdict(int)
        for record in day_resources:
            owner = str(record.get("owner_name") or "").strip()
            store = normalize_store(str(record.get("store_name") or ""))
            if owner and owner != "前台池":
                day_resources_by_coach[(normalize_coach(owner), store)] += 1

        grouped_resources: dict[str, int] = defaultdict(int)
        for record in day_resources:
            grouped_resources[str(record.get("store_name") or "")] += 1

        grouped_revenue: dict[str, float] = defaultdict(float)
        grouped_deals: dict[str, int] = defaultdict(int)
        for record in day_revenue:
            store = str(record.get("store_name") or "")
            grouped_revenue[store] += float(record.get("amount") or 0)
            grouped_deals[store] += 1

        grouped_hours: dict[str, int] = defaultdict(int)
        for (coach, store), hours_count in day_hours_by_coach.items():
            grouped_hours[store] += hours_count

        merged_rows = build_merged_details(
            {
                "coach_daily_breakdown": [
                    [
                        target_date,
                        str(record.get("store_name") or ""),
                        str(record.get("coach") or ""),
                        f"RMB {float(record.get('amount') or 0):,.0f}",
                        1,
                        1 if str(record.get("purchase_type") or "") == "续费" else 0,
                        1 if str(record.get("purchase_type") or "") == "转介绍" else 0,
                    ]
                    for record in day_revenue
                ]
            },
            day_hours_by_coach,
            dict(day_resources_by_coach),
        )

        leading_store = max(STORES, key=lambda store: grouped_resources.get(store, 0)) if STORES else ""
        best_coach = ""
        if day_hours_by_coach:
            best_coach = max(day_hours_by_coach.items(), key=lambda item: item[1])[0][0]

        by_date[target_date] = {
            "overview": [
                ["今日新增资源", str(len(day_resources)), "已切换历史日", False],
                ["今日总业绩", f"RMB {sum(float(record.get('amount') or 0) for record in day_revenue):,.0f}", "已切换历史日", False],
                ["今日总课时", str(sum(day_hours_by_coach.values())), "已切换历史日", False],
                ["今日成交人数", str(len(day_revenue)), "已切换历史日", False],
                ["本月新增资源", str(month_resources_total), "当前月累计", False],
                ["本月总业绩", f"RMB {month_revenue_total:,.0f}", "当前月累计", False],
                ["本月总课时", str(month_hours_total), "当前月累计", False],
                ["本月目标完成度", revenue.get("combined_completion_rate", "0%"), "业绩+课时综合", False],
            ],
            "daily": [
                ["今日新增资源", str(grouped_resources.get(STORES[0], 0)), str(grouped_resources.get(STORES[1], 0)), str(len(day_resources))],
                ["今日总业绩", f"RMB {grouped_revenue.get(STORES[0], 0):,.0f}", f"RMB {grouped_revenue.get(STORES[1], 0):,.0f}", f"RMB {sum(grouped_revenue.values()):,.0f}"],
                ["今日总课时", str(grouped_hours.get(STORES[0], 0)), str(grouped_hours.get(STORES[1], 0)), str(sum(grouped_hours.values()))],
                ["今日成交人数", str(grouped_deals.get(STORES[0], 0)), str(grouped_deals.get(STORES[1], 0)), str(sum(grouped_deals.values()))],
            ],
            "compare": [
                ["今日新增资源", str(grouped_resources.get(STORES[0], 0)), str(grouped_resources.get(STORES[1], 0))],
                ["今日总业绩", f"RMB {grouped_revenue.get(STORES[0], 0):,.0f}", f"RMB {grouped_revenue.get(STORES[1], 0):,.0f}"],
                ["今日总课时", str(grouped_hours.get(STORES[0], 0)), str(grouped_hours.get(STORES[1], 0))],
                ["本月完成度", revenue.get("stores", {}).get(STORES[0], {}).get("month_completion_rate", "0%"), revenue.get("stores", {}).get(STORES[1], {}).get("month_completion_rate", "0%")],
            ],
            "stores": [
                [
                    STORES[0],
                    "a",
                    str(grouped_resources.get(STORES[0], 0)),
                    f"RMB {grouped_revenue.get(STORES[0], 0):,.0f}",
                    str(grouped_hours.get(STORES[0], 0)),
                    revenue.get("stores", {}).get(STORES[0], {}).get("month_revenue", 0) and f"RMB {float(revenue.get('stores', {}).get(STORES[0], {}).get('month_revenue', 0)):,.0f}" or "RMB 0",
                    str(hours.get("stores", {}).get(STORES[0], {}).get("month_hours", 0)),
                    revenue.get("stores", {}).get(STORES[0], {}).get("month_completion_rate", "0%"),
                ],
                [
                    STORES[1],
                    "b",
                    str(grouped_resources.get(STORES[1], 0)),
                    f"RMB {grouped_revenue.get(STORES[1], 0):,.0f}",
                    str(grouped_hours.get(STORES[1], 0)),
                    revenue.get("stores", {}).get(STORES[1], {}).get("month_revenue", 0) and f"RMB {float(revenue.get('stores', {}).get(STORES[1], {}).get('month_revenue', 0)):,.0f}" or "RMB 0",
                    str(hours.get("stores", {}).get(STORES[1], {}).get("month_hours", 0)),
                    revenue.get("stores", {}).get(STORES[1], {}).get("month_completion_rate", "0%"),
                ],
            ],
            "details": merged_rows,
            "leading_store": leading_store,
            "best_coach": best_coach,
            "alert": resources.get("admin", {}).get("alert", ""),
        }

    # 合并已有历史快照：对于当前源文件里已没有记录的历史日期，保留旧快照
    if existing_history and isinstance(existing_history.get("by_date"), dict):
        for past_date, snapshot in existing_history["by_date"].items():
            if past_date not in by_date:
                by_date[past_date] = snapshot
                available_dates.add(past_date)

    return {
        "available_dates": sorted(available_dates, reverse=True),
        "by_date": by_date,
    }


# ──────────────────────────────────────────────
# Step 3: 按教练汇总今日课时（从 sessions_detail CSV）
# ──────────────────────────────────────────────

def build_today_hours_by_coach() -> dict[tuple[str, str], int]:
    """返回 {(coach, store): hours} 今日。"""
    result: dict[tuple[str, str], int] = defaultdict(int)
    # 优先 course_hours_fetch/output，兜底 output
    for search_dir in [
        PROJECT_ROOT / "course_hours_fetch" / "output",
        PROJECT_ROOT / "output",
    ]:
        files = sorted(search_dir.glob(f"sessions_detail_today_{TODAY_KEY}*.csv"))
        if not files:
            files = sorted(search_dir.glob(f"sessions_detail_{TODAY_KEY}*.csv"))
        if not files:  # 兜底：取最新的 today CSV（日期可能是昨天）
            files = sorted(search_dir.glob("sessions_detail_today_*.csv"))
        if files:
            with open(files[-1], encoding="utf-8-sig", newline="") as f:
                for row in csv.DictReader(f):
                    coach = normalize_coach(row.get("教练", ""))
                    store = normalize_store(row.get("门店名称", ""))
                    if coach and store:
                        result[(coach, store)] += 1
            break
    return dict(result)


# ──────────────────────────────────────────────
# Step 4: 按教练汇总今日资源数（从 resources JSON dailyDetails）
# ──────────────────────────────────────────────

def build_today_resources_by_coach(resources: dict) -> dict[tuple[str, str], int]:
    """返回 {(coach, store): resource_count} 今日（仅体验课有教练，问卷星无）。"""
    result: dict[tuple[str, str], int] = defaultdict(int)
    for detail in resources.get("dailyDetails", []):
        # detail: [date, store, customer, source, goal, owner, status, remark]
        if len(detail) < 6:
            continue
        owner = str(detail[5]).strip()   # 跟进人（体验课时是教练名）
        store = normalize_store(str(detail[1]))
        # 只统计有明确教练（非前台池）的资源
        if owner and owner != "前台池":
            result[(owner, store)] += 1
    return dict(result)


def build_trial_conversion_rows() -> list[list[str]]:
    import wjx_data_tool.build_staff_resources_json_v2 as resources_builder
    import build_staff_revenue_json as revenue_builder

    date_key = "日期"
    action_key = "动作"
    store_key_name = "店铺"
    member_key = "会员"
    phone_key = "手机号"

    def clean_name(value: str) -> str:
        return str(value or "").strip().lower()

    def clean_phone(value: str) -> str:
        return "".join(ch for ch in str(value or "") if ch.isdigit())

    def resource_date(value: str) -> str:
        return str(value or "").strip()[:10]

    def earliest_date(values: object) -> str:
        dates = sorted(str(v).strip() for v in (values or []) if str(v).strip())
        return dates[0] if dates else "-"

    def matched_resource_keys(
        store: str,
        customer: str,
        phone: str,
        by_name: dict[tuple[str, str], list[str]],
        by_phone: dict[tuple[str, str], list[str]],
    ) -> list[str]:
        matched: list[str] = []
        phone_value = clean_phone(phone)
        name_value = clean_name(customer)
        if phone_value:
            matched.extend(by_phone.get((store, phone_value), []))
        if name_value:
            matched.extend(by_name.get((store, name_value), []))
        return list(dict.fromkeys(key for key in matched if key))

    task_rows = read_task_rows()
    month_task_records = resources_builder.monthly_task_records()
    resource_records = resources_builder.monthly_records()
    resource_records = resources_builder.supplement_monthly_records(resource_records, month_task_records)
    resource_records = resources_builder.enrich_monthly_records(resource_records, month_task_records)

    resources_by_phone: dict[tuple[str, str], list[str]] = defaultdict(list)
    resources_by_name: dict[tuple[str, str], list[str]] = defaultdict(list)
    grouped: dict[str, dict[str, object]] = {}

    for record in resource_records:
        store = normalize_store(str(record.get("store_name") or ""))
        customer = str(record.get("customer_name") or "").strip()
        phone = clean_phone(str(record.get("contact") or ""))
        coaches = resources_builder.split_coach_names(str(record.get("experience_coach") or ""))
        if not store or not customer or not coaches:
            continue

        name_key = clean_name(customer)
        existing_keys: list[str] = []
        if phone:
            existing_keys.extend(resources_by_phone.get((store, phone), []))
        if name_key:
            existing_keys.extend(resources_by_name.get((store, name_key), []))
        identity = next((key for key in existing_keys if key), f"{store}|{phone or name_key}")
        if identity not in grouped:
            grouped[identity] = {
                "store": store,
                "customer": customer,
                "phone": phone,
                "coaches": [],
                "resource_dates": [],
                "trial_dates": [],
                "deal_dates": [],
                "matched_by_revenue": False,
            }

        item = grouped[identity]
        if len(customer) > len(str(item["customer"] or "")):
            item["customer"] = customer
        if phone and not item["phone"]:
            item["phone"] = phone
        for coach in coaches:
            if coach and coach not in item["coaches"]:
                item["coaches"].append(coach)

        created_at = resource_date(str(record.get("created_at") or ""))
        if created_at and created_at not in item["resource_dates"]:
            item["resource_dates"].append(created_at)

        if name_key:
            if identity not in resources_by_name[(store, name_key)]:
                resources_by_name[(store, name_key)].append(identity)
        if phone:
            if identity not in resources_by_phone[(store, phone)]:
                resources_by_phone[(store, phone)].append(identity)

    for row in task_rows:
        record_date = str(row.get(date_key) or "").strip()
        if not record_date.startswith(MONTH_KEY):
            continue
        if str(row.get(action_key) or "").strip() != "trial_record":
            continue

        store = normalize_store(str(row.get(store_key_name) or "").strip())
        customer = str(row.get(member_key) or "").strip()
        phone = str(row.get(phone_key) or "").strip()
        for identity in matched_resource_keys(store, customer, phone, resources_by_name, resources_by_phone):
            item = grouped.get(identity)
            if item and record_date not in item["trial_dates"]:
                item["trial_dates"].append(record_date)

    for record in revenue_builder.revenue_records():
        if str(record.get("month") or "") != MONTH_KEY:
            continue
        store = normalize_store(str(record.get("store_name") or ""))
        customer = str(record.get("member_name") or "").strip()
        phone = str(record.get("phone") or "").strip()
        record_date = resource_date(str(record.get("date") or ""))
        for identity in matched_resource_keys(store, customer, phone, resources_by_name, resources_by_phone):
            item = grouped.get(identity)
            if not item:
                continue
            item["matched_by_revenue"] = True
            if record_date and record_date not in item["deal_dates"]:
                item["deal_dates"].append(record_date)

    coach_stats: dict[tuple[str, str], dict[str, object]] = {}
    for item in grouped.values():
        has_trial = bool(item["trial_dates"])
        has_deal = bool(item["deal_dates"])
        has_resource = bool(item["resource_dates"])
        baseline_dates = item["trial_dates"] or item["resource_dates"]
        for coach in item.get("coaches", []):
            coach_key = (str(coach), str(item["store"]))
            if coach_key not in coach_stats:
                coach_stats[coach_key] = {
                    "coach": coach_key[0],
                    "store": coach_key[1],
                    "trial_customers": 0,
                    "deal_customers": 0,
                    "cross_day_deals": 0,
                    "source_dates": [],
                    "deal_dates": [],
                    "notes": [],
                }

            stats = coach_stats[coach_key]
            if has_resource and (has_trial or has_deal):
                stats["trial_customers"] = int(stats["trial_customers"]) + 1
            if has_deal:
                stats["deal_customers"] = int(stats["deal_customers"]) + 1
            source_date = earliest_date(item["resource_dates"])
            deal_date = earliest_date(item["deal_dates"])
            if source_date != "-" and source_date not in stats["source_dates"]:
                stats["source_dates"].append(source_date)
            if deal_date != "-" and deal_date not in stats["deal_dates"]:
                stats["deal_dates"].append(deal_date)
            if has_deal and baseline_dates and min(item["deal_dates"]) > min(baseline_dates):
                stats["cross_day_deals"] = int(stats["cross_day_deals"]) + 1
                stats["notes"].append(
                    f"{item['customer']} 跨日成交(资源{earliest_date(item['resource_dates'])}/"
                    f"体验{earliest_date(item['trial_dates'])}/成交{earliest_date(item['deal_dates'])})"
                )
            if has_deal and not has_trial and item.get("matched_by_revenue"):
                stats["notes"].append(
                    f"{item['customer']} 业绩表匹配补记成交(资源{earliest_date(item['resource_dates'])}/"
                    f"成交{earliest_date(item['deal_dates'])})"
                )

    rows: list[list[str]] = []
    for item in sorted(
        coach_stats.values(),
        key=lambda value: (
            -int(value["trial_customers"]),
            -int(value["deal_customers"]),
            value["store"],
            value["coach"],
        ),
    ):
        trial_customers = int(item["trial_customers"])
        deal_customers = int(item["deal_customers"])
        rate = f"{(deal_customers / trial_customers * 100):.1f}%" if trial_customers else "0.0%"
        notes = "；".join(dict.fromkeys(item["notes"])) or "-"
        source_date = "；".join(sorted(dict.fromkeys(item["source_dates"]))) or "-"
        deal_date = "；".join(sorted(dict.fromkeys(item["deal_dates"]))) or "-"
        clean_notes = notes
        for raw_note in dict.fromkeys(item["notes"]):
            if "业绩表匹配补记成交(" in raw_note:
                clean_notes = clean_notes.replace(raw_note, "业绩表补记成交")
            elif "跨日成交(" in raw_note:
                clean_notes = clean_notes.replace(raw_note, "跨日成交")
        clean_notes = clean_notes.strip("；") or "-"
        rows.append(
            [
                str(item["coach"]),
                str(item["store"]),
                str(trial_customers),
                str(deal_customers),
                rate,
                str(item["cross_day_deals"]),
                source_date,
                deal_date,
                clean_notes,
            ]
        )
    return rows


# ──────────────────────────────────────────────
# Step 5: 构建合并 details 表
# ──────────────────────────────────────────────

def build_merged_details(revenue: dict, hours_by_coach: dict, resources_by_coach: dict) -> list[list]:
    """
    details 表格式（对应 staff-admin.html detailTable）：
    [日期, 门店, 教练, 新增资源, 业绩, 总课时, 成交人数, 续费人数, 转介绍人数, 备注]
    """
    # 以 coach_daily_breakdown 为主（有业绩的教练）
    breakdown = revenue.get("coach_daily_breakdown", [])
    # 同时纳入只有课时、没有业绩的教练
    covered: set[tuple[str, str]] = set()
    rows: list[list] = []

    for item in breakdown:
        # item: [date, store, coach, revenue_str, deals, renewals, referrals]
        if len(item) < 7:
            continue
        coach = normalize_coach(str(item[2]))
        store = normalize_store(str(item[1]))
        key = (coach, store)
        covered.add(key)

        hours = hours_by_coach.get(key, 0)
        resources = resources_by_coach.get(key, 0)
        rows.append([
            item[0],                    # 日期
            store,                      # 门店
            coach,                      # 教练
            str(resources),             # 新增资源
            item[3],                    # 业绩（RMB x,xxx）
            str(hours),                 # 总课时
            str(item[4]),               # 成交人数
            str(item[5]),               # 续费人数
            str(item[6]),               # 转介绍人数
            "图片识别业绩明细",
        ])

    # 补充只有课时的教练（没有业绩记录）
    for (coach, store), hours in hours_by_coach.items():
        if (coach, store) in covered:
            continue
        resources = resources_by_coach.get((coach, store), 0)
        rows.append([
            TODAY_KEY,
            store,
            coach,
            str(resources),
            "RMB 0",
            str(hours),
            "0", "0", "0",
            "课时数据",
        ])

    # 按门店+课时降序排列
    rows.sort(key=lambda r: (r[1], -int(r[5] or 0)))
    return rows


# ──────────────────────────────────────────────
# Step 6: 补全 admin.html stores 卡片中的完成率
# ──────────────────────────────────────────────

def build_coach_store_hints(task_rows: list[dict[str, str]]) -> dict[str, str]:
    hints: dict[str, Counter[str]] = defaultdict(Counter)

    for row in task_rows:
        coach = normalize_coach(str(row.get("教练") or "").strip())
        store = normalize_store(str(row.get("店铺") or "").strip(), default="")
        if coach and store:
            hints[coach][store] += 1

    month_csv = Path(PROJECT_ROOT / "course_hours_fetch" / "output" / f"sessions_detail_month_{MONTH_KEY}.csv")
    if month_csv.exists():
        with month_csv.open("r", encoding="utf-8-sig", newline="") as file:
            for row in csv.DictReader(file):
                coach = normalize_coach(str(row.get("教练") or "").strip())
                store = normalize_store(str(row.get("门店名称") or "").strip(), default="")
                if coach and store:
                    hints[coach][store] += 3

    try:
        import build_staff_revenue_json as revenue_builder

        for record in revenue_builder.revenue_records():
            if str(record.get("month") or "") != MONTH_KEY:
                continue
            coach = normalize_coach(str(record.get("coach") or "").strip())
            store = normalize_store(str(record.get("store_name") or "").strip(), default="")
            if coach and store:
                hints[coach][store] += 2
    except Exception:
        pass

    resolved: dict[str, str] = {}
    for coach, counter in hints.items():
        if counter:
            resolved[coach] = counter.most_common(1)[0][0]
    return resolved


def build_monthly_target_summary(task_rows: list[dict[str, str]]) -> dict[str, object]:
    coach_store_hints = build_coach_store_hints(task_rows)
    entries: list[dict[str, object]] = []

    for row in task_rows:
        record_date = str(row.get("日期") or "").strip()
        if record_date and not record_date.startswith(MONTH_KEY):
            continue

        raw_text = str(row.get("原始文字") or "").strip()
        image_path = str(row.get("图片路径") or "").strip()
        observed_at = record_date or ""
        entries.extend(extract_target_entries(raw_text, image_path, observed_at))

    manual_target_path = PROJECT_ROOT / "output" / f"manual_monthly_targets_{MONTH_KEY}.json"
    if manual_target_path.exists():
        try:
            manual_entries = json.loads(manual_target_path.read_text(encoding="utf-8"))
            if isinstance(manual_entries, list):
                entries.extend(manual_entries)
        except Exception as exc:
            _log(f"manual monthly targets skipped: {exc}")

    summary = summarize_targets(entries, coach_store_hints)
    store_targets = {
        store: max(
            float(summary.get("store_totals", {}).get(store) or 0),
            float(MIN_STORE_TARGETS.get(store) or 0),
        )
        for store in STORES
    }
    summary["store_totals"] = store_targets
    summary["fallback_used"] = not bool(entries)
    return summary


def build_completion_rates(revenue: dict, hours: dict, monthly_target_summary: dict[str, object]) -> dict[str, str]:
    """返回 {store: completion_rate_str}，综合业绩+课时双维度。"""
    rates: dict[str, str] = {}
    dynamic_store_targets = monthly_target_summary.get("store_totals") or {}
    for store in STORES:
        rev_data = (revenue.get("stores") or {}).get(store, {})
        hrs_data = (hours.get("stores") or {}).get(store, {})

        month_rev = float(rev_data.get("month_revenue") or 0)
        rev_target = float(dynamic_store_targets.get(store) or MONTHLY_REVENUE_TARGETS.get(store, 1))
        rev_rate = month_rev / rev_target

        month_hrs = int(hrs_data.get("month_hours") or 0)
        hrs_target = MONTHLY_HOURS_TARGETS.get(store, 1)
        hrs_rate = month_hrs / hrs_target

        # 综合完成率：业绩权重 60%，课时权重 40%
        combined = rev_rate * 0.6 + hrs_rate * 0.4
        rates[store] = f"{combined * 100:.0f}%"
    return rates


# ──────────────────────────────────────────────
# Step 7: 写回 JSON
# ──────────────────────────────────────────────

def patch_revenue_json(
    revenue: dict,
    merged_details: list,
    completion_rates: dict,
    trial_conversion_rows: list[list[str]],
    weekly_summary: dict[str, object],
    monthly_target_summary: dict[str, object],
    daily_history: dict[str, object],
) -> None:
    revenue["details"] = merged_details
    revenue["trial_conversion"] = trial_conversion_rows
    revenue["weekly_summary"] = weekly_summary
    revenue["monthly_target_summary"] = monthly_target_summary
    revenue["daily_history"] = daily_history
    # 把完成率写入 stores
    dynamic_store_targets = monthly_target_summary.get("store_totals") or {}
    for store, combined_rate in completion_rates.items():
        if store in (revenue.get("stores") or {}):
            store_obj = revenue["stores"][store]
            target_rev = float(dynamic_store_targets.get(store) or MONTHLY_REVENUE_TARGETS.get(store, 0))
            month_rev = float(store_obj.get("month_revenue") or 0)
            store_obj["month_target_revenue"] = target_rev
            store_obj["month_completion_rate"] = completion_rate(month_rev, target_rev)
            store_obj["combined_completion_rate"] = combined_rate
    # 全店合并完成率（两店平均）
    all_rates = [int(r.strip("%")) for r in completion_rates.values() if r.endswith("%")]
    if all_rates:
        revenue["combined_completion_rate"] = f"{round(sum(all_rates) / len(all_rates))}%"
    revenue["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    path = CLOUD_DATA_DIR / "staff-revenue.json"
    path.write_text(json.dumps(revenue, ensure_ascii=False, indent=2), encoding="utf-8")
    _log(f"  → staff-revenue.json 已更新（details: {len(merged_details)} 行）")


def patch_hours_json(hours: dict, completion_rates: dict, monthly_target_summary: dict[str, object]) -> None:
    dynamic_store_targets = monthly_target_summary.get("store_totals") or {}
    hours["monthly_target_summary"] = monthly_target_summary
    for store, combined_rate in completion_rates.items():
        if store in (hours.get("stores") or {}):
            store_obj = hours["stores"][store]
            store_obj["combined_completion_rate"] = combined_rate
            # Keep hour completion rate untouched; this value is for cross-page display only.
            store_obj["month_target_revenue"] = float(dynamic_store_targets.get(store) or MONTHLY_REVENUE_TARGETS.get(store, 0))
    path = CLOUD_DATA_DIR / "staff-admin-course-hours.json"
    path.write_text(json.dumps(hours, ensure_ascii=False, indent=2), encoding="utf-8")
    _log("  → staff-admin-course-hours.json 已更新（完成率）")


# ──────────────────────────────────────────────
# 主入口
# ──────────────────────────────────────────────

def main() -> None:
    _log("=" * 50)
    _log(f"开始构建所有 JSON 数据  {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    _log("=" * 50)

    # 在 builders 覆盖文件之前，先保存已有的历史快照
    existing_daily_history = load_json("staff-revenue.json").get("daily_history")
    if existing_daily_history:
        existing_count = len(existing_daily_history.get("available_dates", []))
        _log(f"已有历史快照 {existing_count} 天，将合并保留")

    # Step 1: 分别构建三个 JSON
    run_builders()

    # Step 2: 读取
    revenue = load_json("staff-revenue.json")
    resources = load_json("staff-resources.json")
    hours = load_json("staff-admin-course-hours.json")

    # Step 3-4: 汇总今日课时和资源（按教练）
    hours_by_coach = build_today_hours_by_coach()
    resources_by_coach = build_today_resources_by_coach(resources)
    _log(f"今日课时教练数: {len(hours_by_coach)}，体验课资源教练数: {len(resources_by_coach)}")

    # Step 5: 合并 details 表
    merged_details = build_merged_details(revenue, hours_by_coach, resources_by_coach)
    _log(f"合并 details 共 {len(merged_details)} 行")

    trial_conversion_rows = build_trial_conversion_rows()
    _log(f"??????? {len(trial_conversion_rows)} ?")
    weekly_summary = build_weekly_summary()
    _log(f"week summary: {weekly_summary.get('week_range', '')}")
    task_rows = read_task_rows()
    date_anomalies = build_task_date_anomaly_report(task_rows)
    _log(f"业务日期异常记录: {date_anomalies.get('count', 0)}")
    monthly_target_summary = build_monthly_target_summary(task_rows)
    _log(f"monthly targets: {monthly_target_summary.get('store_totals', {})}")
    daily_history = build_daily_history(revenue, resources, hours, existing_history=existing_daily_history)
    _log(f"daily history dates: {len(daily_history.get('available_dates', []))}")

    # Step 6: 计算综合完成率
    completion_rates = build_completion_rates(revenue, hours, monthly_target_summary)
    _log(f"完成率: {completion_rates}")

    # Step 7: 写回
    patch_revenue_json(revenue, merged_details, completion_rates, trial_conversion_rows, weekly_summary, monthly_target_summary, daily_history)
    patch_hours_json(hours, completion_rates, monthly_target_summary)

    # Step 8: 聚合周/月/季/年数据
    build_aggregates()

    _log("=" * 50)
    _log("全部构建完成")
    _log("=" * 50)


# ──────────────────────────────────────────────
# 聚合：周 / 月 / 季 / 年
# ──────────────────────────────────────────────

def _load_archive_month(month_key: str) -> tuple[dict, dict, dict]:
    """读取 archive 目录中某月的三个 JSON，返回 (revenue, resources, hours)。"""
    arc = CLOUD_DATA_DIR / "archive" / month_key
    def _read(name: str) -> dict:
        p = arc / f"{name}-{month_key}.json"
        if p.exists():
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {}
    return _read("staff-revenue"), _read("staff-resources"), _read("staff-admin-course-hours")


def _month_summary(rev: dict, res: dict, hrs: dict, month_key: str) -> dict:
    """从单月三个 JSON 提取标准月度摘要。"""
    stores_rev = rev.get("stores") or {}
    stores_hrs = hrs.get("stores") or {}
    monthly_res = res.get("monthlySummary") or []

    def _res_val(label: str) -> int:
        for row in monthly_res:
            if row and row[0] == label:
                try:
                    return int(row[1])
                except Exception:
                    return 0
        return 0

    store_rows = []
    for store in STORES:
        sr = stores_rev.get(store) or {}
        sh = stores_hrs.get(store) or {}
        rev_rate = float((sr.get("month_completion_rate") or "0%").rstrip("%") or 0)
        hrs_rate = float((sh.get("month_completion_rate") or "0%").rstrip("%") or 0)
        combined = rev_rate * 0.6 + hrs_rate * 0.4
        store_rows.append({
            "store": store,
            "revenue": float(sr.get("month_revenue") or 0),
            "revenue_target": float(sr.get("month_target_revenue") or MONTHLY_REVENUE_TARGETS.get(store, 0)),
            "revenue_rate": sr.get("month_completion_rate") or "0%",
            "deals": int(sr.get("month_deals") or 0),
            "renewals": int(sr.get("month_renewals") or 0),
            "referrals": int(sr.get("month_referrals") or 0),
            "hours": int(sh.get("month_hours") or 0),
            "hours_target": int(sh.get("month_target_hours") or MONTHLY_HOURS_TARGETS.get(store, 0)),
            "hours_rate": sh.get("month_completion_rate") or "0%",
            "combined_rate": f"{combined:.0f}%",
        })

    # 按教练合并：业绩 + 课时 + 体验转化 + 续费 + 转介绍
    coach_map: dict[tuple[str, str], dict] = {}

    for row in (rev.get("revenue_rank") or []):
        if len(row) >= 3:
            key = (str(row[0]), str(row[1]))
            coach_map.setdefault(key, _empty_coach_stat(row[0], row[1]))
            coach_map[key]["revenue"] += float(row[2] or 0)

    for row in (hrs.get("session_rank") or []):
        if len(row) >= 4:
            key = (str(row[0]), str(row[1]))
            coach_map.setdefault(key, _empty_coach_stat(row[0], row[1]))
            coach_map[key]["hours"] += int(row[2] or 0)
            coach_map[key]["students"] += int(row[3] or 0)

    for row in (rev.get("trial_conversion") or []):
        if len(row) >= 6:
            key = (str(row[0]), str(row[1]))
            coach_map.setdefault(key, _empty_coach_stat(row[0], row[1]))
            coach_map[key]["trial"] += int(row[2] or 0)
            coach_map[key]["trial_deals"] += int(row[3] or 0)
            coach_map[key]["cross_day"] += int(row[5] or 0)

    for store_name, sr in (rev.get("stores") or {}).items():
        # 续费/转介绍只有门店级别，暂按门店均摊到有业绩的教练
        coaches_in_store = [k for k in coach_map if k[1] == store_name and coach_map[k]["revenue"] > 0]
        n = len(coaches_in_store) or 1
        renewals = int(sr.get("month_renewals") or 0)
        referrals = int(sr.get("month_referrals") or 0)
        for k in coaches_in_store:
            coach_map[k]["renewals"] += round(renewals / n)
            coach_map[k]["referrals"] += round(referrals / n)

    # 计算体验转化率，综合评分排序
    coach_stats = []
    for stat in coach_map.values():
        t = stat["trial"]
        stat["trial_rate"] = f"{stat['trial_deals']/t*100:.1f}%" if t else "0.0%"
        # 综合评分：业绩40% + 课时25% + 体验转化率20% + 转介绍15%
        rev_score = stat["revenue"] / 10000
        hrs_score = stat["hours"] * 0.5
        trial_score = (stat["trial_deals"] / t * 100 * 0.2) if t else 0
        ref_score = stat["referrals"] * 5
        stat["score"] = rev_score + hrs_score + trial_score + ref_score
        coach_stats.append(stat)

    coach_stats.sort(key=lambda x: -x["score"])

    return {
        "month": month_key,
        "total_revenue": float(rev.get("month_total_revenue") or 0),
        "total_deals": int(rev.get("month_deals") or 0),
        "total_hours": int(hrs.get("month_total_hours") or 0),
        "total_resources": _res_val("本月新增资源"),
        "total_arrived": _res_val("本月到店人数"),
        "combined_rate": rev.get("combined_completion_rate") or "0%",
        "stores": store_rows,
        "coach_stats": coach_stats,
        "trial_conversion": rev.get("trial_conversion") or [],
        "weekly_summary": rev.get("weekly_summary") or {},
    }


def _empty_coach_stat(coach: str, store: str) -> dict:
    return {
        "coach": str(coach), "store": str(store),
        "revenue": 0.0, "hours": 0, "students": 0,
        "trial": 0, "trial_deals": 0, "trial_rate": "0.0%",
        "renewals": 0, "referrals": 0, "cross_day": 0, "score": 0.0,
    }


def _aggregate_months(month_summaries: list[dict]) -> dict:
    """将多个月度摘要聚合为一个汇总块。"""
    if not month_summaries:
        return {}

    total_revenue = sum(m["total_revenue"] for m in month_summaries)
    total_deals = sum(m["total_deals"] for m in month_summaries)
    total_hours = sum(m["total_hours"] for m in month_summaries)
    total_resources = sum(m["total_resources"] for m in month_summaries)
    total_arrived = sum(m["total_arrived"] for m in month_summaries)

    # 按门店聚合
    store_agg: dict[str, dict] = {}
    for m in month_summaries:
        for s in m["stores"]:
            name = s["store"]
            if name not in store_agg:
                store_agg[name] = {
                    "store": name,
                    "revenue": 0.0, "revenue_target": 0.0,
                    "deals": 0, "renewals": 0, "referrals": 0,
                    "hours": 0, "hours_target": 0,
                }
            store_agg[name]["revenue"] += s["revenue"]
            store_agg[name]["revenue_target"] += s["revenue_target"]
            store_agg[name]["deals"] += s["deals"]
            store_agg[name]["renewals"] += s["renewals"]
            store_agg[name]["referrals"] += s["referrals"]
            store_agg[name]["hours"] += s["hours"]
            store_agg[name]["hours_target"] += s["hours_target"]

    for s in store_agg.values():
        rev_rate = s["revenue"] / s["revenue_target"] * 100 if s["revenue_target"] else 0
        hrs_rate = s["hours"] / s["hours_target"] * 100 if s["hours_target"] else 0
        combined = rev_rate * 0.6 + hrs_rate * 0.4
        s["revenue_rate"] = f"{rev_rate:.0f}%"
        s["hours_rate"] = f"{hrs_rate:.0f}%"
        s["combined_rate"] = f"{combined:.0f}%"

    # 按教练聚合 coach_stats
    coach_agg: dict[tuple[str, str], dict] = {}
    for m in month_summaries:
        for c in m.get("coach_stats") or []:
            key = (c["coach"], c["store"])
            if key not in coach_agg:
                coach_agg[key] = {
                    "coach": c["coach"], "store": c["store"],
                    "revenue": 0.0, "hours": 0, "students": 0,
                    "trial": 0, "trial_deals": 0,
                    "renewals": 0, "referrals": 0, "cross_day": 0,
                }
            a = coach_agg[key]
            a["revenue"] += c.get("revenue", 0)
            a["hours"] += c.get("hours", 0)
            a["students"] += c.get("students", 0)
            a["trial"] += c.get("trial", 0)
            a["trial_deals"] += c.get("trial_deals", 0)
            a["renewals"] += c.get("renewals", 0)
            a["referrals"] += c.get("referrals", 0)
            a["cross_day"] += c.get("cross_day", 0)

    coach_stats = []
    for stat in coach_agg.values():
        t = stat["trial"]
        stat["trial_rate"] = f"{stat['trial_deals']/t*100:.1f}%" if t else "0.0%"
        rev_score = stat["revenue"] / 10000
        hrs_score = stat["hours"] * 0.5
        trial_score = (stat["trial_deals"] / t * 100 * 0.2) if t else 0
        ref_score = stat["referrals"] * 5
        stat["score"] = rev_score + hrs_score + trial_score + ref_score
        coach_stats.append(stat)
    coach_stats.sort(key=lambda x: -x["score"])

    # 月度趋势（用于折线图）
    trend = [
        {
            "month": m["month"],
            "revenue": m["total_revenue"],
            "deals": m["total_deals"],
            "hours": m["total_hours"],
            "resources": m["total_resources"],
            "arrived": m["total_arrived"],
        }
        for m in sorted(month_summaries, key=lambda x: x["month"])
    ]

    return {
        "months": [m["month"] for m in month_summaries],
        "total_revenue": total_revenue,
        "total_deals": total_deals,
        "total_hours": total_hours,
        "total_resources": total_resources,
        "total_arrived": total_arrived,
        "stores": list(store_agg.values()),
        "coach_stats": coach_stats,
        "trend": trend,
    }


def build_aggregates() -> None:
    """
    扫描 archive 目录所有月份，聚合生成 staff-aggregates.json。
    结构：
      {
        "updated_at": "...",
        "current_month": "2026-04",
        "available_months": ["2026-04", ...],
        "monthly": { "2026-04": <month_summary>, ... },
        "weekly":  { "2026-W15": <week_summary>, ... },   # 从 daily_history 聚合
        "quarterly": { "2026-Q2": <agg>, ... },
        "yearly":    { "2026": <agg>, ... },
      }
    """
    _log("构建聚合数据 (周/月/季/年) ...")

    archive_root = CLOUD_DATA_DIR / "archive"
    month_keys: list[str] = []
    if archive_root.exists():
        for d in sorted(archive_root.iterdir()):
            if d.is_dir() and len(d.name) == 7 and d.name[4] == "-":
                month_keys.append(d.name)

    # 当前月也纳入（用实时 JSON）
    if MONTH_KEY not in month_keys:
        month_keys.append(MONTH_KEY)
    month_keys = sorted(set(month_keys))

    # 读取所有月度摘要
    monthly: dict[str, dict] = {}
    for mk in month_keys:
        if mk == MONTH_KEY:
            rev = load_json("staff-revenue.json")
            res = load_json("staff-resources.json")
            hrs = load_json("staff-admin-course-hours.json")
        else:
            rev, res, hrs = _load_archive_month(mk)
        if rev or res or hrs:
            monthly[mk] = _month_summary(rev, res, hrs, mk)

    # 周汇总：从 daily_history 聚合（当前月）
    weekly: dict[str, dict] = {}
    rev_now = load_json("staff-revenue.json")
    daily_hist = rev_now.get("daily_history") or {}
    by_date = daily_hist.get("by_date") or {}
    week_buckets: dict[str, list[dict]] = defaultdict(list)
    for date_str, snap in by_date.items():
        try:
            d = datetime.strptime(date_str, "%Y-%m-%d").date()
            iso = d.isocalendar()
            week_key = f"{iso[0]}-W{iso[1]:02d}"
            week_buckets[week_key].append((date_str, snap))
        except Exception:
            continue

    for week_key, day_snaps in week_buckets.items():
        w_revenue = 0.0
        w_deals = 0
        w_hours = 0
        w_resources = 0
        store_rev: dict[str, float] = defaultdict(float)
        store_hrs: dict[str, int] = defaultdict(int)
        store_res: dict[str, int] = defaultdict(int)
        dates = []
        for date_str, snap in day_snaps:
            dates.append(date_str)
            for row in (snap.get("daily") or []):
                if not row:
                    continue
                label = row[0]
                try:
                    val_a = float(str(row[1]).replace("RMB", "").replace(",", "").strip()) if row[1] else 0
                    val_b = float(str(row[2]).replace("RMB", "").replace(",", "").strip()) if len(row) > 2 and row[2] else 0
                except Exception:
                    val_a = val_b = 0
                if "业绩" in label:
                    store_rev[STORES[0]] += val_a
                    store_rev[STORES[1]] += val_b
                    w_revenue += val_a + val_b
                elif "课时" in label:
                    store_hrs[STORES[0]] += int(val_a)
                    store_hrs[STORES[1]] += int(val_b)
                    w_hours += int(val_a + val_b)
                elif "资源" in label:
                    store_res[STORES[0]] += int(val_a)
                    store_res[STORES[1]] += int(val_b)
                    w_resources += int(val_a + val_b)
                elif "成交" in label:
                    w_deals += int(val_a + val_b)

        dates_sorted = sorted(dates)
        weekly[week_key] = {
            "week": week_key,
            "date_range": f"{dates_sorted[0]} ~ {dates_sorted[-1]}" if dates_sorted else "",
            "days": len(dates),
            "total_revenue": w_revenue,
            "total_deals": w_deals,
            "total_hours": w_hours,
            "total_resources": w_resources,
            "stores": [
                {"store": STORES[0], "revenue": store_rev[STORES[0]], "hours": store_hrs[STORES[0]], "resources": store_res[STORES[0]]},
                {"store": STORES[1], "revenue": store_rev[STORES[1]], "hours": store_hrs[STORES[1]], "resources": store_res[STORES[1]]},
            ],
        }

    # 季度聚合（自然季：1-3月Q1，4-6月Q2，7-9月Q3，10-12月Q4）
    quarterly: dict[str, dict] = {}
    quarter_buckets: dict[str, list[dict]] = defaultdict(list)
    for mk, ms in monthly.items():
        try:
            year, month_num = int(mk[:4]), int(mk[5:7])
            q = (month_num - 1) // 3 + 1
            quarter_buckets[f"{year}-Q{q}"].append(ms)
        except Exception:
            continue
    for qk, summaries in quarter_buckets.items():
        agg = _aggregate_months(summaries)
        agg["quarter"] = qk
        quarterly[qk] = agg

    # 年度聚合
    yearly: dict[str, dict] = {}
    year_buckets: dict[str, list[dict]] = defaultdict(list)
    for mk, ms in monthly.items():
        year_buckets[mk[:4]].append(ms)
    for yk, summaries in year_buckets.items():
        agg = _aggregate_months(summaries)
        agg["year"] = yk
        yearly[yk] = agg

    out = {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "current_month": MONTH_KEY,
        "available_months": sorted(monthly.keys(), reverse=True),
        "monthly": monthly,
        "weekly": dict(sorted(weekly.items(), reverse=True)),
        "quarterly": dict(sorted(quarterly.items(), reverse=True)),
        "yearly": dict(sorted(yearly.items(), reverse=True)),
    }

    out_path = CLOUD_DATA_DIR / "staff-aggregates.json"
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    _log(f"  → staff-aggregates.json 已生成（{len(monthly)} 月 / {len(weekly)} 周 / {len(quarterly)} 季 / {len(yearly)} 年）")


if __name__ == "__main__":
    main()
