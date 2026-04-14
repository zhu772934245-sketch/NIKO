from __future__ import annotations

import csv
import json
import re
import shutil
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

from openpyxl import load_workbook

from business_date import infer_business_date

def parse_text_to_task(text: str) -> dict:
    # 懒加载 image_parser（含 PaddleOCR），只在运行时需要时才触发
    from image_parser import parse_text_to_task as _parse
    return _parse(text)
from coach_config import (
    normalize_coach, normalize_store as normalize_store_name,
    STORES, MONTHLY_REVENUE_TARGETS, completion_rate,
)

PROJECT_ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = PROJECT_ROOT / "output"
CLOUD_DATA_DIR = PROJECT_ROOT / "cloud" / "data"
ARCHIVE_DIR = CLOUD_DATA_DIR / "archive"

TARGET_DATE = date.today()
TODAY_KEY = TARGET_DATE.strftime("%Y-%m-%d")
MONTH_KEY = TARGET_DATE.strftime("%Y-%m")

TARGET_JSON = CLOUD_DATA_DIR / "staff-revenue.json"
TARGET_CSV = CLOUD_DATA_DIR / "staff-revenue.csv"
TARGET_READABLE_CSV = CLOUD_DATA_DIR / "业绩查阅版.csv"


def normalize_action(value: str | None) -> str:
    return (value or "").strip()


def _normalize_coach_local(value: str | None) -> str:
    return normalize_coach(value) if value else "未分配教练"


def normalize_member(value: str | None) -> str:
    text = (value or "").strip()
    for keyword in ("来源", "卡种", "卡名", "金额", "电话", "手机", "备注", "收款"):
        index = text.find(keyword)
        if index > 0:
            text = text[:index].strip()
    return text or "未填写会员"


def apply_store_override(
    store: str,
    record_date: str,
    coach: str,
    member: str,
    phone: str,
    card_name: str,
) -> str:
    """Fix known store mislabels from OCR/manual input."""
    normalized_member = (member or "").strip()
    normalized_phone = "".join(ch for ch in str(phone or "") if ch.isdigit())
    normalized_card = (card_name or "").strip().lower()

    # 已确认的门店纠偏：这些记录应归属 LATTE拿铁私教健身
    member_hits = {"曾湘柅", "曾湘彤", "邓敏"}
    if (
        normalized_phone == "15116242419"
        or normalized_phone == "19305365774"  # 2026-04-04 陈女士
        or (
            record_date == "2026-04-10"
            and normalized_member in member_hits
            and "洁洁" in (coach or "")
            and ("春夏焕新计划" in normalized_card or "vip综合年卡" in normalized_card)
        )
        or normalized_phone in {"18173773661", "16673271091"}
    ):
        return normalize_store_name("LATTE拿铁私教健身")

    return store


def looks_like_questionnaire_false_sale(text: str) -> bool:
    """Skip questionnaire screenshots that mention suggested card/amount."""
    markers = [
        "您的身",
        "您的体重",
        "可以联系到您的电话",
        "训练诉求",
        "身体情况",
        "来源问卷",
    ]
    marker_count = sum(1 for marker in markers if marker in text)
    has_card_amount = "卡种" in text and "金额" in text
    return has_card_amount and marker_count >= 2


def parse_amount(value: object) -> float:
    text = "" if value is None else str(value).strip()
    if not text:
        return 0.0
    try:
        return float(text)
    except ValueError:
        return 0.0


def classify_purchase(raw_text: str, source: str, card_name: str) -> str:
    combined = " ".join([raw_text, source, card_name])
    if any(keyword in combined for keyword in ("续费", "复购", "续卡", "续课")):
        return "续费"
    source_text = (source or "").strip()
    if any(keyword in source_text for keyword in ("转介绍", "推荐", "介绍", "老带新", "朋友")):
        return "转介绍"
    without_card_advice = re.sub(r"推荐\s*卡种\s*[:：]?\s*[^\n\s]*", " ", combined)
    if any(keyword in without_card_advice for keyword in ("转介绍", "推荐人", "介绍人", "老带新")):
        return "转介绍"
    return "成交"


def read_rows(path: Path) -> list[dict[str, object]]:
    workbook = load_workbook(path, data_only=True, read_only=True)
    sheet = workbook.active
    rows = list(sheet.iter_rows(values_only=True))
    if not rows:
        return []
    headers = [str(cell).strip() if cell is not None else "" for cell in rows[0]]
    result: list[dict[str, object]] = []
    for raw_row in rows[1:]:
        if not raw_row or not any(value is not None and str(value).strip() for value in raw_row):
            continue
        result.append(
            {
                headers[index]: raw_row[index]
                for index in range(min(len(headers), len(raw_row)))
                if headers[index]
            }
        )
    return result


def task_files() -> list[Path]:
    return sorted(
        path for path in OUTPUT_DIR.glob("daily_tasks_*.xlsx")
        if ".before_" not in path.name and ".backup" not in path.name
    )


def _detect_coach_split(raw_text: str) -> list[dict] | None:
    from image_parser import detect_coach_split
    return detect_coach_split(raw_text)


def dedupe_similar_records(records: list[dict[str, object]]) -> list[dict[str, object]]:
    grouped: dict[tuple[str, str, str, str, str, str, str], dict[str, object]] = {}

    def _norm(value: object) -> str:
        return str(value or "").strip().lower()

    def _norm_coach(value: object) -> str:
        coach = _norm(value)
        if coach in {"", "-", "未分配教练", "未分配", "无"}:
            return ""
        return coach

    def _score(record: dict[str, object]) -> tuple[int, int, int]:
        phone = "".join(ch for ch in str(record.get("phone") or "") if ch.isdigit())
        has_named_coach = 1 if _norm_coach(record.get("coach")) else 0
        has_valid_phone = 1 if len(phone) == 11 else 0
        return (has_named_coach, has_valid_phone, len(phone))

    for record in records:
        key = (
            _norm(record.get("date")),
            _norm(record.get("store_name")),
            _norm(record.get("member_name")),
            _norm(record.get("phone")),
            _norm(record.get("card_name")),
            f"{float(record.get('amount') or 0):.2f}",
            _norm(record.get("source")),
        )
        current = grouped.get(key)
        if current is None:
            grouped[key] = record
            continue

        current_score = _score(current)
        record_score = _score(record)
        if record_score > current_score:
            grouped[key] = record
    return list(grouped.values())


def revenue_records() -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    seen_keys: set[tuple[str, ...]] = set()
    for file_path in task_files():
        for row in read_rows(file_path):
            action = normalize_action(row.get("动作"))
            raw_text = str(row.get("原始文字") or "").strip()
            parsed = {}
            if not action:
                has_amount = parse_amount(row.get("金额")) > 0
                has_card = bool(str(row.get("卡名") or "").strip())
                if (has_amount or has_card) and raw_text:
                    parsed = parse_text_to_task(raw_text)
                    action = normalize_action(parsed.get("action"))
            if action != "create_member_and_bind_card":
                continue

            record_date = (
                str(row.get("业务日期") or "").strip()
                or infer_business_date(str(row.get("日期") or "").strip(), raw_text, fallback_year=TARGET_DATE.year)
                or TODAY_KEY
            )
            store = normalize_store_name(str(row.get("店铺") or parsed.get("store") or ""))
            coach = _normalize_coach_local(str(row.get("教练") or parsed.get("coach") or ""))
            member = normalize_member(str(row.get("会员") or parsed.get("member_name") or ""))
            card_name = str(row.get("卡名") or parsed.get("card_name") or "").strip()
            source = str(row.get("来源") or parsed.get("source") or "").strip()
            amount = parse_amount(row.get("金额")) or parse_amount(parsed.get("amount"))
            purchase_type = classify_purchase(raw_text, source, card_name)
            phone = str(row.get("手机号") or parsed.get("phone") or "").strip()


            store = apply_store_override(store, record_date, coach, member, phone, card_name)
            base_key = (record_date, store, member, phone, card_name, f"{amount:.2f}", raw_text)

            # 多教练分单：拆成多条，每条按比例分配金额
            coach_split = _detect_coach_split(raw_text) if raw_text else None
            if coach_split and len(coach_split) >= 2:
                for split in coach_split:
                    split_coach = split["coach"]
                    split_amount = round(amount * split["ratio"], 2)
                    split_key = base_key + (split_coach,)
                    if split_key in seen_keys:
                        continue
                    seen_keys.add(split_key)
                    records.append({
                        "date": record_date,
                        "month": record_date[:7],
                        "coach": split_coach,
                        "member_name": member,
                        "phone": phone,
                        "card_name": card_name,
                        "store_name": store,
                        "amount": split_amount,
                        "purchase_type": purchase_type,
                        "raw_text": raw_text,
                        "source": source,
                    })
            else:
                dedupe_key = base_key + (coach,)
                if dedupe_key in seen_keys:
                    continue
                seen_keys.add(dedupe_key)
                records.append({
                    "date": record_date,
                    "month": record_date[:7],
                    "coach": coach,
                    "member_name": member,
                    "phone": phone,
                    "card_name": card_name,
                    "store_name": store,
                    "amount": amount,
                    "purchase_type": purchase_type,
                    "raw_text": raw_text,
                    "source": source,
                })
    return dedupe_similar_records(records)


def by_date(records: list[dict[str, object]], date_key: str) -> list[dict[str, object]]:
    return [record for record in records if record["date"] == date_key]


def by_month(records: list[dict[str, object]], month_key: str) -> list[dict[str, object]]:
    return [record for record in records if record["month"] == month_key]


def sum_amount(records: list[dict[str, object]]) -> float:
    return round(sum(float(record["amount"]) for record in records), 2)


def count_type(records: list[dict[str, object]], purchase_type: str) -> int:
    return sum(1 for record in records if record["purchase_type"] == purchase_type)


def coach_rank(records: list[dict[str, object]]) -> list[list[object]]:
    grouped: dict[tuple[str, str], dict[str, object]] = {}
    for record in records:
        key = (str(record["coach"]), str(record["store_name"]))
        if key not in grouped:
            grouped[key] = {"coach": key[0], "store_name": key[1], "amount": 0.0}
        grouped[key]["amount"] = round(float(grouped[key]["amount"]) + float(record["amount"]), 2)
    sorted_rows = sorted(grouped.values(), key=lambda item: (-float(item["amount"]), item["coach"]))
    return [[item["coach"], item["store_name"], float(item["amount"])] for item in sorted_rows]


def store_breakdown(today_records: list[dict[str, object]], month_records: list[dict[str, object]]) -> dict[str, dict[str, object]]:
    result: dict[str, dict[str, object]] = {}
    for store in STORES:
        store_today = [r for r in today_records if r["store_name"] == store]
        store_month = [r for r in month_records if r["store_name"] == store]
        month_rev = sum_amount(store_month)
        target = MONTHLY_REVENUE_TARGETS.get(store, 0)
        result[store] = {
            "today_revenue": sum_amount(store_today),
            "month_revenue": month_rev,
            "month_target_revenue": target,
            "month_completion_rate": completion_rate(month_rev, target),
            "today_deals": len(store_today),
            "month_deals": len(store_month),
            "today_renewals": count_type(store_today, "续费"),
            "today_referrals": count_type(store_today, "转介绍"),
            "month_renewals": count_type(store_month, "续费"),
            "month_referrals": count_type(store_month, "转介绍"),
        }
    return result


def coach_breakdown(today_records: list[dict[str, object]]) -> list[list[object]]:
    grouped: dict[tuple[str, str], dict[str, object]] = {}
    for record in today_records:
        key = (str(record["coach"]), str(record["store_name"]))
        if key not in grouped:
            grouped[key] = {
                "date": str(record["date"]),
                "store_name": key[1],
                "coach": key[0],
                "revenue": 0.0,
                "deals": 0,
                "renewals": 0,
                "referrals": 0,
            }
        grouped[key]["revenue"] = round(float(grouped[key]["revenue"]) + float(record["amount"]), 2)
        grouped[key]["deals"] = int(grouped[key]["deals"]) + 1
        if record["purchase_type"] == "续费":
            grouped[key]["renewals"] = int(grouped[key]["renewals"]) + 1
        if record["purchase_type"] == "转介绍":
            grouped[key]["referrals"] = int(grouped[key]["referrals"]) + 1
    rows = sorted(grouped.values(), key=lambda item: (-float(item["revenue"]), item["coach"]))
    return [
        [
            item["date"],
            item["store_name"],
            item["coach"],
            f'RMB {float(item["revenue"]):,.0f}',
            int(item["deals"]),
            int(item["renewals"]),
            int(item["referrals"]),
        ]
        for item in rows
    ]


def monthly_coach_revenue(records: list[dict[str, object]]) -> dict[str, object]:
    grouped: dict[tuple[str, str], dict[str, object]] = {}
    details: list[dict[str, object]] = []
    for record in records:
        coach = str(record.get("coach") or "")
        store = str(record.get("store_name") or "")
        amount = float(record.get("amount") or 0)
        purchase_type = str(record.get("purchase_type") or "")
        key = (coach, store)
        if key not in grouped:
            grouped[key] = {
                "coach": coach,
                "store_name": store,
                "amount": 0.0,
                "deals": 0,
                "renewals": 0,
                "referrals": 0,
            }
        grouped[key]["amount"] = round(float(grouped[key]["amount"]) + amount, 2)
        grouped[key]["deals"] = int(grouped[key]["deals"]) + 1
        if purchase_type == "续费":
            grouped[key]["renewals"] = int(grouped[key]["renewals"]) + 1
        if purchase_type == "转介绍":
            grouped[key]["referrals"] = int(grouped[key]["referrals"]) + 1

        details.append(
            {
                "date": str(record.get("date") or ""),
                "store_name": store,
                "coach": coach,
                "member_name": str(record.get("member_name") or ""),
                "phone": str(record.get("phone") or ""),
                "card_name": str(record.get("card_name") or ""),
                "amount": amount,
                "purchase_type": purchase_type,
                "source": str(record.get("source") or ""),
            }
        )

    summary = sorted(
        grouped.values(),
        key=lambda item: (-float(item["amount"]), str(item["store_name"]), str(item["coach"])),
    )
    details.sort(key=lambda item: (item["coach"], item["store_name"], item["date"], item["member_name"]))
    return {"summary": summary, "details": details}


def build_payload() -> dict[str, object]:
    records = revenue_records()
    today_records = by_date(records, TODAY_KEY)
    month_records = by_month(records, MONTH_KEY)
    stores = store_breakdown(today_records, month_records)
    monthly_coaches = monthly_coach_revenue(month_records)
    return {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "today_total_revenue": sum_amount(today_records),
        "month_total_revenue": sum_amount(month_records),
        "today_deals": len(today_records),
        "month_deals": len(month_records),
        "today_renewals": count_type(today_records, "续费"),
        "today_referrals": count_type(today_records, "转介绍"),
        "stores": stores,
        "revenue_rank": coach_rank(month_records),
        "coach_daily_breakdown": coach_breakdown(today_records),
        "monthly_coach_revenue": monthly_coaches,
        "today_records": today_records,
    }


def write_local_csv(payload: dict[str, object]) -> None:
    rows: list[list[object]] = [
        ["类型", "名称", "门店", "数值", "附加值"],
        ["概览", "更新时间", "", payload["updated_at"], ""],
        ["概览", "今日总业绩", "", payload["today_total_revenue"], ""],
        ["概览", "本月总业绩", "", payload["month_total_revenue"], ""],
        ["概览", "今日成交人数", "", payload["today_deals"], ""],
        ["概览", "今日续费人数", "", payload["today_renewals"], ""],
        ["概览", "今日转介绍人数", "", payload["today_referrals"], ""],
    ]
    stores = payload.get("stores", {})
    if isinstance(stores, dict):
        for store_name, store_data in stores.items():
            if not isinstance(store_data, dict):
                continue
            rows.append(["门店", "今日业绩", store_name, store_data.get("today_revenue", 0), ""])
            rows.append(["门店", "本月业绩", store_name, store_data.get("month_revenue", 0), ""])
    for row in payload.get("coach_daily_breakdown", []):
        rows.append(["教练", row[2], row[1], row[3], f"成交{row[4]}/续费{row[5]}/转介绍{row[6]}"])
    with TARGET_CSV.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerows(rows)


def write_readable_csv(payload: dict[str, object]) -> None:
    rows: list[list[object]] = [
        ["业绩总览"],
        ["更新时间", payload["updated_at"]],
        ["今日总业绩", payload["today_total_revenue"]],
        ["本月总业绩", payload["month_total_revenue"]],
        ["今日成交人数", payload["today_deals"]],
        ["今日续费人数", payload["today_renewals"]],
        ["今日转介绍人数", payload["today_referrals"]],
        [],
        ["门店汇总"],
        ["门店名称", "今日业绩", "本月业绩", "今日成交", "今日续费", "今日转介绍"],
    ]
    stores = payload.get("stores", {})
    if isinstance(stores, dict):
        for store_name, store_data in stores.items():
            rows.append([
                store_name,
                store_data.get("today_revenue", 0),
                store_data.get("month_revenue", 0),
                store_data.get("today_deals", 0),
                store_data.get("today_renewals", 0),
                store_data.get("today_referrals", 0),
            ])
    rows.extend([[], ["教练当日明细"], ["日期", "门店", "教练", "业绩", "成交人数", "续费人数", "转介绍人数"]])
    rows.extend(payload.get("coach_daily_breakdown", []))
    with TARGET_READABLE_CSV.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerows(rows)


def archive_monthly_files() -> None:
    archive_month_dir = ARCHIVE_DIR / MONTH_KEY
    archive_month_dir.mkdir(parents=True, exist_ok=True)
    for source_path, target_path in {
        TARGET_JSON: archive_month_dir / f"staff-revenue-{MONTH_KEY}.json",
        TARGET_CSV: archive_month_dir / f"staff-revenue-{MONTH_KEY}.csv",
        TARGET_READABLE_CSV: archive_month_dir / f"业绩查阅版-{MONTH_KEY}.csv",
    }.items():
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
