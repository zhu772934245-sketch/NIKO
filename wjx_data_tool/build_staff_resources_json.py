from __future__ import annotations

import csv
import json
import shutil
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path

from openpyxl import load_workbook


BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
MASTER_DIR = BASE_DIR / "data" / "master"
DAILY_DIR = MASTER_DIR / "每日资源"
CLOUD_DATA_DIR = PROJECT_ROOT / "cloud" / "data"
ARCHIVE_DIR = CLOUD_DATA_DIR / "archive"

TARGET_DATE = date.today()
MONTH_KEY = TARGET_DATE.strftime("%Y-%m")
TODAY_KEY = TARGET_DATE.strftime("%Y-%m-%d")

TARGET_JSON = CLOUD_DATA_DIR / "staff-resources.json"
TARGET_CSV = CLOUD_DATA_DIR / "staff-resources.csv"
TARGET_READABLE_CSV = CLOUD_DATA_DIR / "资源查阅版.csv"

MONTH_SOURCE_FILE = MASTER_DIR / "新课资源表.xlsx"
DAILY_SOURCE_FILES = {
    "LATTE拿铁私教健身": DAILY_DIR / "LATTE私教健身馆.xlsx",
    "LATTE 运动艺术空间": DAILY_DIR / "LATTE运动艺术空间.xlsx",
}

STORE_NAME_MAP = {
    "LATTE私教健身馆": "LATTE拿铁私教健身",
    "LATTE拿铁私教健身": "LATTE拿铁私教健身",
    "LATTE私教健身馆 客户问卷": "LATTE拿铁私教健身",
    "LATTE运动艺术空间": "LATTE 运动艺术空间",
    "LATTE拿铁运动艺术空间": "LATTE 运动艺术空间",
    "LATTE拿铁运动艺术空间  客户问卷": "LATTE 运动艺术空间",
    "LATTE拿铁运动艺术空间 客户问卷": "LATTE 运动艺术空间",
}

ONLINE_CHANNEL_KEYWORDS = ("美团", "大众点评", "点评", "小红书", "抖音", "微信", "线上", "问卷", "表单")
REFERRAL_KEYWORDS = ("转介绍", "推荐", "老带新", "介绍")
NATURAL_KEYWORDS = ("自然到店", "到店", "进店", "到访")


def read_sheet_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    workbook = load_workbook(path, data_only=True, read_only=True)
    sheet = workbook.active
    rows = list(sheet.iter_rows(values_only=True))
    if not rows:
        return []
    headers = [str(cell).strip() if cell is not None else "" for cell in rows[0]]
    result: list[dict[str, str]] = []
    for raw_row in rows[1:]:
        if not raw_row or not any(value is not None and str(value).strip() for value in raw_row):
            continue
        result.append(
            {
                headers[index]: ("" if value is None else str(value).strip())
                for index, value in enumerate(raw_row)
                if index < len(headers) and headers[index]
            }
        )
    return result


def normalize_store_name(value: str | None, fallback: str = "") -> str:
    text = (value or "").strip()
    if text in STORE_NAME_MAP:
        return STORE_NAME_MAP[text]
    for key, target in STORE_NAME_MAP.items():
        if key and key in text:
            return target
    if fallback:
        return fallback
    return text or "未识别门店"


def normalize_status(value: str | None) -> str:
    text = (value or "").strip()
    return text or "待分配"


def normalize_owner(value: str | None, source_channel: str | None = None) -> str:
    text = (value or "").strip()
    if text:
        return text
    # 体验课来源格式 "体验课-教练名"，从来源渠道提取教练名作为跟进人
    channel = (source_channel or "").strip()
    if channel.startswith("体验课-"):
        coach = channel[len("体验课-"):].strip()
        if coach:
            return coach
    return "前台池"


def normalize_channel(value: str | None) -> str:
    text = (value or "").strip()
    return text or "线上咨询"


def channel_bucket(channel: str) -> str:
    if any(keyword in channel for keyword in NATURAL_KEYWORDS):
        return "自然到店"
    if any(keyword in channel for keyword in REFERRAL_KEYWORDS):
        return "转介绍"
    if any(keyword in channel for keyword in ONLINE_CHANNEL_KEYWORDS):
        return "线上咨询"
    return "线上咨询"


def parse_datetime_text(value: str | None) -> datetime | None:
    text = (value or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def parse_date_text(value: str | None) -> date | None:
    parsed = parse_datetime_text(value)
    return parsed.date() if parsed else None


def dedupe_key(record: dict[str, str]) -> tuple[str, str, str]:
    return (
        record.get("store_name", ""),
        record.get("customer_name", ""),
        record.get("contact", ""),
    )


def summarize_goal(value: str | None) -> str:
    text = (value or "").replace("┋", " / ").strip()
    return text or "未填写"


def is_contacted(status: str) -> bool:
    return status not in {"", "待分配", "待跟进"}


def is_arrived(status: str) -> bool:
    return any(keyword in status for keyword in ("到店", "预约", "体验"))


def is_deal(status: str) -> bool:
    return any(keyword in status for keyword in ("成交", "签单", "购卡", "转化"))


def is_high_intent(status: str) -> bool:
    return any(keyword in status for keyword in ("高意向", "已到店", "预约", "体验"))


def daily_records() -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for store_name, path in DAILY_SOURCE_FILES.items():
        for row in read_sheet_rows(path):
            row_date = (row.get("日期") or "").strip()
            if row_date != TODAY_KEY:
                continue
            record = {
                "date": row_date,
                "store_name": normalize_store_name(row.get("门店"), fallback=store_name),
                "customer_name": (row.get("姓名") or "").strip() or "未填写",
                "contact": (row.get("联系方式") or "").strip(),
                "source_channel": normalize_channel(row.get("来源渠道")),
                "source_type": channel_bucket(normalize_channel(row.get("来源渠道"))),
                "goal": summarize_goal(row.get("训练目标")),
                "owner_name": normalize_owner(row.get("跟进人") or row.get("负责人"), row.get("来源渠道")),
                "status": "已完成首联",
                "remark": (row.get("备注") or "").strip(),
            }
            key = dedupe_key(record)
            if key in seen:
                continue
            seen.add(key)
            records.append(record)
    return sorted(records, key=lambda item: (item["store_name"], item["customer_name"], item["contact"]))


def monthly_records() -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for row in read_sheet_rows(MONTH_SOURCE_FILE):
        record_dt = parse_datetime_text(row.get("录入日期"))
        if not record_dt or record_dt.strftime("%Y-%m") != MONTH_KEY:
            continue
        store_name = normalize_store_name(row.get("门店") or row.get("来源问卷"))
        record = {
            "month": MONTH_KEY,
            "store_name": store_name,
            "customer_name": (row.get("姓名") or "").strip() or "未填写",
            "contact": (row.get("联系方式") or "").strip(),
            "source_channel": normalize_channel(row.get("来源渠道")),
            "source_type": channel_bucket(normalize_channel(row.get("来源渠道"))),
            "goal": summarize_goal(row.get("训练目标")),
            "owner_name": normalize_owner(row.get("跟进人") or row.get("负责人"), row.get("来源渠道")),
            "status": "已完成首联",
            "remark": (row.get("备注") or "").strip(),
            "created_at": record_dt.strftime("%Y-%m-%d %H:%M:%S"),
        }
        key = dedupe_key(record)
        if key in seen:
            continue
        seen.add(key)
        records.append(record)
    return sorted(records, key=lambda item: (item["store_name"], item["customer_name"], item["contact"]))


def build_daily_summary(records: list[dict[str, str]]) -> list[list[str]]:
    total = len(records)
    contacted = total
    high_intent = 0
    pending = 0
    contacted_rate = "首联率 100%"
    high_intent_rate = f"占今日 {high_intent / total * 100:.1f}%" if total else "占今日 0%"
    pending_note = "问卷星资源已首联完成"
    return [
        ["今日新增资源", str(total), "问卷星今日新增", ""],
        ["已完成首联", str(contacted), contacted_rate, ""],
        ["高意向资源", str(high_intent), high_intent_rate, ""],
        ["待分配资源", str(pending), pending_note, ""],
    ]


def build_daily_store_rows(records: list[dict[str, str]]) -> list[list[object]]:
    grouped: dict[str, dict[str, int]] = defaultdict(lambda: {"自然到店": 0, "转介绍": 0, "线上咨询": 0})
    for record in records:
        grouped[record["store_name"]][record["source_type"]] += 1
    rows: list[list[object]] = []
    for store_name in DAILY_SOURCE_FILES:
        bucket = grouped.get(store_name, {"自然到店": 0, "转介绍": 0, "线上咨询": 0})
        total = bucket["自然到店"] + bucket["转介绍"] + bucket["线上咨询"]
        rows.append([store_name, bucket["自然到店"], bucket["转介绍"], bucket["线上咨询"], total])
    return rows


def build_daily_status_rows(records: list[dict[str, str]]) -> list[list[object]]:
    total = len(records)
    return [["已完成首联", total, "问卷星资源默认完成首联"]] if total else [["已完成首联", 0, "今日暂无新增资源"]]


def build_daily_detail_rows(records: list[dict[str, str]]) -> list[list[str]]:
    return [
        [
            record["date"],
            record["store_name"],
            record["customer_name"],
            record["source_channel"],
            record["goal"],
            record["owner_name"],
            "已完成首联",
            record["remark"] or "-",
        ]
        for record in records
    ]


def build_monthly_summary(records: list[dict[str, str]]) -> list[list[str]]:
    total = len(records)
    contacted = total
    arrived = 0
    deals = 0
    contacted_rate = "有效跟进率 100%"
    arrived_rate = f"到店转化 {arrived / total * 100:.1f}%" if total else "到店转化 0%"
    deal_rate = f"成交转化 {deals / total * 100:.1f}%" if total else "成交转化 0%"
    return [
        ["本月新增资源", str(total), "问卷星本月累计", ""],
        ["本月有效跟进", str(contacted), contacted_rate, ""],
        ["本月到店人数", str(arrived), arrived_rate, ""],
        ["本月成交人数", str(deals), deal_rate, ""],
    ]


def build_monthly_store_rows(records: list[dict[str, str]]) -> list[list[str]]:
    total = len(records)
    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    for record in records:
        grouped[record["store_name"]].append(record)
    rows: list[list[str]] = []
    for store_name in DAILY_SOURCE_FILES:
        store_records = grouped.get(store_name, [])
        count = len(store_records)
        share = f"{count / total * 100:.1f}%" if total else "0.0%"
        followed = count
        rate = "100.0%" if count else "0.0%"
        rows.append([store_name, str(count), share, rate])
    return rows


def build_monthly_channel_rows(records: list[dict[str, str]]) -> list[list[str]]:
    total = len(records)
    grouped = Counter(record["source_type"] for record in records)
    notes = {
        "线上咨询": "问卷/点评/线上线索",
        "自然到店": "门店自然到访",
        "转介绍": "老带新与熟客推荐",
    }
    return [
        [channel, str(count), f"{count / total * 100:.1f}%" if total else "0.0%", notes.get(channel, "-")]
        for channel, count in grouped.most_common()
    ] or [["线上咨询", "0", "0.0%", "本月暂无新增资源"]]


def build_monthly_detail_rows(records: list[dict[str, str]]) -> list[list[str]]:
    grouped: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    for record in records:
        grouped[(record["store_name"], record["owner_name"])].append(record)

    rows: list[list[str]] = []
    for (store_name, owner_name), owner_records in sorted(grouped.items()):
        total = len(owner_records)
        followed = total
        arrived = 0
        deals = 0
        notes = "问卷星资源默认完成首联"
        rows.append([MONTH_KEY, store_name, owner_name, str(total), str(followed), str(arrived), str(deals), notes])
    return rows or [[MONTH_KEY, "双店汇总", "前台池", "0", "0", "0", "0", "本月暂无新增资源"]]


def build_payload() -> dict[str, object]:
    daily = daily_records()
    monthly = monthly_records()
    daily_store_rows = build_daily_store_rows(daily)
    daily_totals_by_store = {row[0]: int(row[4]) for row in daily_store_rows}
    leading_store = max(daily_totals_by_store.items(), key=lambda item: item[1])[0] if daily_totals_by_store else "双店暂无新增"
    low_store = min(daily_totals_by_store.items(), key=lambda item: item[1])[0] if daily_totals_by_store else "双店暂无新增"

    return {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "today_date": TODAY_KEY,
        "month": MONTH_KEY,
        "hero": {
            "today_total": len(daily),
            "month_total": len(monthly),
            "leading_store": leading_store,
            "alert": f"{low_store} 今日新增偏弱，建议补流量" if daily_totals_by_store else "今日暂无新增资源",
        },
        "dailySummary": build_daily_summary(daily),
        "dailyStores": daily_store_rows,
        "dailyStatus": build_daily_status_rows(daily),
        "dailyDetails": build_daily_detail_rows(daily),
        "monthlySummary": build_monthly_summary(monthly),
        "monthlyStores": build_monthly_store_rows(monthly),
        "monthlyChannels": build_monthly_channel_rows(monthly),
        "monthlyDetails": build_monthly_detail_rows(monthly),
        "admin": {
            "today_total": len(daily),
            "month_total": len(monthly),
            "stores": {
                row[0]: {
                    "today": int(row[4]),
                    "month": int(next((month_row[1] for month_row in build_monthly_store_rows(monthly) if month_row[0] == row[0]), 0)),
                }
                for row in daily_store_rows
            },
            "alert": f"{low_store} 今日新增偏弱，建议补流量" if daily_totals_by_store else "今日暂无新增资源",
        },
    }


def write_local_csv(payload: dict[str, object]) -> None:
    rows: list[list[object]] = [
        ["类型", "名称", "门店", "数值", "附加值"],
        ["概览", "更新时间", "", payload["updated_at"], ""],
    ]
    hero = payload.get("hero", {})
    if isinstance(hero, dict):
        rows.extend(
            [
                ["概览", "今日新增资源", "", hero.get("today_total", 0), ""],
                ["概览", "本月新增资源", "", hero.get("month_total", 0), ""],
                ["概览", "今日领先门店", "", hero.get("leading_store", ""), ""],
            ]
        )

    for row in payload.get("dailyStores", []):
        rows.append(["每日门店", "今日新增", row[0], row[4], ""])
    for row in payload.get("monthlyStores", []):
        rows.append(["月度门店", "本月新增", row[0], row[1], row[2]])
    for row in payload.get("monthlyDetails", []):
        rows.append(["月度明细", row[2], row[1], row[3], row[7]])

    with TARGET_CSV.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerows(rows)


def write_readable_csv(payload: dict[str, object]) -> None:
    hero = payload.get("hero", {})
    rows: list[list[object]] = [
        ["资源总览"],
        ["更新时间", hero and payload.get("updated_at", "")],
        ["今日新增资源", hero.get("today_total", 0) if isinstance(hero, dict) else 0],
        ["本月新增资源", hero.get("month_total", 0) if isinstance(hero, dict) else 0],
        ["今日领先门店", hero.get("leading_store", "") if isinstance(hero, dict) else ""],
        [],
        ["每日门店汇总"],
        ["门店名称", "自然到店", "转介绍", "线上咨询", "今日合计"],
    ]
    rows.extend(payload.get("dailyStores", []))
    rows.extend([[], ["月度门店汇总"], ["门店名称", "本月新增", "占比", "有效跟进率"]])
    rows.extend(payload.get("monthlyStores", []))
    rows.extend([[], ["每日资源明细"], ["日期", "门店", "客户", "来源", "意向", "跟进人", "状态", "备注"]])
    rows.extend(payload.get("dailyDetails", []))

    with TARGET_READABLE_CSV.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerows(rows)


def archive_monthly_files() -> None:
    archive_month_dir = ARCHIVE_DIR / MONTH_KEY
    archive_month_dir.mkdir(parents=True, exist_ok=True)
    archive_targets = {
        TARGET_JSON: archive_month_dir / f"staff-resources-{MONTH_KEY}.json",
        TARGET_CSV: archive_month_dir / f"staff-resources-{MONTH_KEY}.csv",
        TARGET_READABLE_CSV: archive_month_dir / f"资源查阅版-{MONTH_KEY}.csv",
    }
    for source_path, target_path in archive_targets.items():
        shutil.copyfile(source_path, target_path)


def main() -> None:
    payload = build_payload()
    CLOUD_DATA_DIR.mkdir(parents=True, exist_ok=True)
    TARGET_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    write_local_csv(payload)
    write_readable_csv(payload)
    archive_monthly_files()
    print(f"[输出] {TARGET_JSON}")


if __name__ == "__main__":
    main()
