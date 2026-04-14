from __future__ import annotations

import csv
import json
import shutil
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path

from openpyxl import load_workbook

from business_date import infer_business_date as infer_row_business_date


BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
MASTER_DIR = BASE_DIR / "data" / "master"
DAILY_DIR = MASTER_DIR / "每日资源"
RAW_EXPORT_BASE = BASE_DIR / "data" / "raw_exports"
CLOUD_DATA_DIR = PROJECT_ROOT / "cloud" / "data"
ARCHIVE_DIR = CLOUD_DATA_DIR / "archive"
OUTPUT_DIR = PROJECT_ROOT / "output"

TARGET_DATE = date.today()
MONTH_KEY = TARGET_DATE.strftime("%Y-%m")
TODAY_KEY = TARGET_DATE.strftime("%Y-%m-%d")

TARGET_JSON = CLOUD_DATA_DIR / "staff-resources.json"
TARGET_CSV = CLOUD_DATA_DIR / "staff-resources.csv"
TARGET_READABLE_CSV = CLOUD_DATA_DIR / "资源查阅版.csv"

MONTH_SOURCE_FILE = MASTER_DIR / "新课资源表.xlsx"
QUESTIONNAIRE_MASTER_FILE = MASTER_DIR / "customer_questionnaire_master.xlsx"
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
DAILY_NATURAL_KEYWORDS = ("自然到店", "到店", "进店", "到访", "来访", "到店参观")
MONTHLY_OFFLINE_KEYWORDS = ("来访", "到店参观", "到访", "到店", "进店", "自然到店")

# 门店名关键字集合，用于过滤误入客户名字段的门店名
_STORE_NAME_TOKENS: frozenset[str] = frozenset(
    name.replace(" ", "").lower()
    for mapping in (STORE_NAME_MAP.keys(), STORE_NAME_MAP.values())
    for name in mapping
    if name
)


def is_store_name(name: str) -> bool:
    """判断字符串是否看起来像门店名（防止门店名误填为客户姓名）。
    同时处理截断的门店名（如"Latte运动艺术空"代替"Latte运动艺术空间"）。
    """
    token = name.replace(" ", "").lower()
    # 精确匹配
    if token in _STORE_NAME_TOKENS:
        return True
    # token 是某个门店名的子串（处理截断情况，要求至少4个字符）
    if len(token) >= 4 and any(token in s for s in _STORE_NAME_TOKENS):
        return True
    # 某个门店名是 token 的子串（处理附加字符情况）
    if any(s in token for s in _STORE_NAME_TOKENS if len(s) >= 4):
        return True
    return False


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


def read_task_rows(path: Path) -> list[dict[str, str]]:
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
                headers[index]: ("" if raw_row[index] is None else str(raw_row[index]).strip())
                for index in range(min(len(headers), len(raw_row)))
                if headers[index]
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


def normalize_owner(value: str | None, source_channel: str | None = None) -> str:
    text = (value or "").strip()
    if text:
        return text
    channel = (source_channel or "").strip()
    if channel.startswith("体验课-"):
        coach = channel[len("体验课-"):].strip()
        if coach:
            return coach
    return "前台池"


def normalize_channel(value: str | None) -> str:
    text = (value or "").strip()
    return text or "线上咨询"


def daily_channel_bucket(channel: str) -> str:
    if any(keyword in channel for keyword in DAILY_NATURAL_KEYWORDS):
        return "自然到店"
    if any(keyword in channel for keyword in REFERRAL_KEYWORDS):
        return "转介绍"
    if any(keyword in channel for keyword in ONLINE_CHANNEL_KEYWORDS):
        return "线上咨询"
    return "线上咨询"


def monthly_channel_bucket(channel: str) -> str:
    if any(keyword in channel for keyword in REFERRAL_KEYWORDS):
        return "转介绍"
    if any(keyword in channel for keyword in MONTHLY_OFFLINE_KEYWORDS):
        return "线下咨询"
    if any(keyword in channel for keyword in ONLINE_CHANNEL_KEYWORDS):
        return "线上咨询"
    return "线上咨询"


def parse_datetime_text(value: str | None) -> datetime | None:
    text = (value or "").strip()
    if not text:
        return None
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y/%m/%d %H:%M:%S",
        "%Y/%m/%d %H:%M",
        "%Y-%m-%d",
        "%Y/%m/%d",
    ):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _find_first_matching_key(row: dict[str, str], keywords: tuple[str, ...]) -> str:
    for key in row.keys():
        key_text = str(key or "").strip()
        if key_text and any(keyword in key_text for keyword in keywords):
            return key_text
    return ""


def load_raw_export_submission_index() -> dict[tuple[str, str, str], str]:
    """
    key: (store_name, customer_name, normalized_contact)
    value: earliest submit datetime from raw exports in current month
    """
    if not RAW_EXPORT_BASE.exists():
        return {}

    indexed: dict[tuple[str, str, str], datetime] = {}
    month_dirs = sorted(path for path in RAW_EXPORT_BASE.iterdir() if path.is_dir() and path.name.startswith(MONTH_KEY))
    for day_dir in month_dirs:
        for file_path in day_dir.glob("*.xlsx"):
            store_name = normalize_store_name(file_path.stem)
            for row in read_sheet_rows(file_path):
                submit_key = _find_first_matching_key(row, ("提交答卷时间", "提交时间", "填写时间"))
                name_key = _find_first_matching_key(row, ("姓名", "称呼"))
                contact_key = _find_first_matching_key(row, ("联系方式", "电话", "手机"))
                submitted = parse_datetime_text(row.get(submit_key, "")) if submit_key else None
                if submitted is None or submitted.strftime("%Y-%m") != MONTH_KEY:
                    continue
                customer_name = (row.get(name_key, "") or "").strip() if name_key else ""
                contact = normalize_contact((row.get(contact_key, "") or "").strip()) if contact_key else ""
                if not customer_name:
                    continue
                key = (store_name, customer_name, contact)
                old = indexed.get(key)
                if old is None or submitted < old:
                    indexed[key] = submitted
                # Fallback key without store in case store labels differ across sources.
                any_store_key = ("", customer_name, contact)
                old_any = indexed.get(any_store_key)
                if old_any is None or submitted < old_any:
                    indexed[any_store_key] = submitted

    return {key: value.strftime("%Y-%m-%d %H:%M:%S") for key, value in indexed.items()}


def normalize_contact(value: str | None) -> str:
    return "".join(ch for ch in str(value or "") if ch.isdigit())


TEST_RESOURCE_KEYWORDS = ("测试号", "测试1", "测试一")

# Known OCR name aliases: questionnaire name → canonical name
CUSTOMER_NAME_ALIASES: dict[str, str] = {
    "张尧钰": "张亮钰、来致、小钱",  # questionnaire OCR variant → image record name
    "杨路遥": "张路瑶",
    "孙歆璇": "孙歆媃",
}

def normalize_customer_name(name: str) -> str:
    return CUSTOMER_NAME_ALIASES.get((name or "").strip(), (name or "").strip())


def is_test_resource_record(record: dict[str, str]) -> bool:
    return any(
        keyword in str(value or "")
        for keyword in TEST_RESOURCE_KEYWORDS
        for value in record.values()
    )


def dedupe_key(record: dict[str, str]) -> tuple[str, str, str]:
    return (
        record.get("store_name", ""),
        record.get("customer_name", ""),
        normalize_contact(record.get("contact", "")),
    )


def filled_score(record: dict[str, str]) -> int:
    return sum(1 for value in record.values() if value and value not in ("-", "未填写", "图片识别补录"))


def best_record(group: list[dict[str, str]]) -> dict[str, str]:
    return max(
        group,
        key=lambda r: (
            1 if normalize_contact(r.get("contact", "")) else 0,
            1 if r.get("goal") and r.get("goal") != "未填写" else 0,
            filled_score(r),
        ),
    )


def smart_dedupe_daily(records: list[dict[str, str]]) -> list[dict[str, str]]:
    """同日同门店同姓名同来源的问卷重复，只保留信息最完整的一条。"""
    groups: dict[tuple[str, str, str, str], list[dict[str, str]]] = defaultdict(list)
    for record in records:
        groups[
            (
                record.get("date", ""),
                record.get("store_name", ""),
                record.get("customer_name", ""),
                record.get("source_channel", ""),
            )
        ].append(record)
    return [best_record(group) for group in groups.values()]


def smart_dedupe_monthly(records: list[dict[str, str]]) -> list[dict[str, str]]:
    """二次去重：同门店+同姓名+同日期的多条记录保留信息最完整的一条。
    主要处理同一人在源表中联系方式填写不一致（一条空、一条有号码）的情况。
    """
    groups: dict[tuple[str, str, str], list[dict[str, str]]] = defaultdict(list)
    for record in records:
        date_key = (record.get("created_at") or MONTH_KEY)[:10]
        groups[(record["store_name"], record["customer_name"], date_key)].append(record)
    result: list[dict[str, str]] = []
    for group in groups.values():
        if len(group) == 1:
            result.append(group[0])
        else:
            result.append(best_record(group))
    return result


def summarize_goal(value: str | None) -> str:
    text = (value or "").replace("┋", " / ").strip()
    return text or "未填写"


def daily_records() -> list[dict[str, str]]:
    return daily_records_for_date(TODAY_KEY)


def latest_daily_date() -> str:
    available_dates: list[str] = []
    for path in DAILY_SOURCE_FILES.values():
        for row in read_sheet_rows(path):
            row_date = (row.get("日期") or "").strip()
            if row_date and row_date <= TODAY_KEY:
                available_dates.append(row_date)
    return max(available_dates) if available_dates else TODAY_KEY


def daily_records_for_date(target_date: str) -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for store_name, path in DAILY_SOURCE_FILES.items():
        for row in read_sheet_rows(path):
            row_date = (row.get("日期") or "").strip()
            if row_date != target_date:
                continue
            record = {
                "date": row_date,
                "store_name": normalize_store_name(row.get("门店"), fallback=store_name),
                "customer_name": normalize_customer_name((row.get("姓名") or "").strip() or "未填写"),
                "contact": (row.get("联系方式") or "").strip(),
                "source_channel": normalize_channel(row.get("来源渠道")),
                "source_type": daily_channel_bucket(normalize_channel(row.get("来源渠道"))),
                "goal": summarize_goal(row.get("训练目标")),
                "owner_name": normalize_owner(row.get("跟进人") or row.get("负责人"), row.get("来源渠道")),
                "status": "已完成首联",
                "remark": (row.get("备注") or "").strip(),
            }
            if is_store_name(record["customer_name"]):
                continue
            if is_test_resource_record(record):
                continue
            key = dedupe_key(record)
            if key in seen:
                continue
            seen.add(key)
            records.append(record)
    records = smart_dedupe_daily(records)
    return sorted(records, key=lambda item: (item["store_name"], item["customer_name"], item["contact"]))


def monthly_records() -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    raw_export_submissions = load_raw_export_submission_index()
    for row in read_sheet_rows(MONTH_SOURCE_FILE):
        submit_dt = parse_datetime_text(row.get("提交时间"))
        import_dt = parse_datetime_text(row.get("录入日期"))
        record_dt = submit_dt or import_dt
        if not record_dt or record_dt.strftime("%Y-%m") != MONTH_KEY:
            continue
        store_name = normalize_store_name(row.get("门店") or row.get("来源问卷"))
        customer_name = (row.get("姓名") or "").strip() or "未填写"
        contact = (row.get("联系方式") or "").strip()
        normalized_contact = normalize_contact(contact)
        override_created_at = raw_export_submissions.get((store_name, customer_name, normalized_contact))
        if not override_created_at:
            override_created_at = raw_export_submissions.get(("", customer_name, normalized_contact))
        record = {
            "month": MONTH_KEY,
            "store_name": store_name,
            "customer_name": customer_name,
            "contact": contact,
            "source_channel": normalize_channel(row.get("来源渠道")),
            "source_type": daily_channel_bucket(normalize_channel(row.get("来源渠道"))),
            "monthly_channel_type": monthly_channel_bucket(normalize_channel(row.get("来源渠道"))),
            "goal": summarize_goal(row.get("训练目标")),
            "owner_name": normalize_owner(row.get("跟进人") or row.get("负责人"), row.get("来源渠道")),
            "status": "已完成首联",
            "remark": (row.get("备注") or "").strip(),
            "created_at": override_created_at or (submit_dt or record_dt).strftime("%Y-%m-%d %H:%M:%S"),
            "source_form": (row.get("来源问卷") or "").strip(),
        }
        if is_store_name(record["customer_name"]):
            continue
        if is_test_resource_record(record):
            continue
        key = dedupe_key(record)
        if key in seen:
            continue
        seen.add(key)
        records.append(record)
    return sorted(records, key=lambda item: (item["store_name"], item["customer_name"], item["contact"]))


def monthly_task_records() -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    task_paths = sorted(
        path for path in OUTPUT_DIR.glob("daily_tasks_*.xlsx")
        if ".before_" not in path.name and ".backup" not in path.name
    )
    for path in task_paths:
        for row in read_task_rows(path):
            record_date = (row.get("日期") or "").strip()
            if not record_date.startswith(MONTH_KEY):
                continue
            action = (row.get("动作") or "").strip()
            if action not in {"trial_record", "create_member_and_bind_card"}:
                continue
            row_date = (
                str(row.get("业务日期") or "").strip()
                or infer_row_business_date(record_date, row.get("原始文字"), fallback_year=TARGET_DATE.year)
                or TODAY_KEY
            )
            records.append(
                {
                    "date": row_date,
                    "store_name": normalize_store_name(row.get("店铺")),
                    "customer_name": (row.get("会员") or "").strip(),
                    "contact": (row.get("手机号") or "").strip(),
                    "coach_name": (row.get("教练") or "").strip(),
                    "action": action,
                    "card_name": (row.get("卡名") or "").strip(),
                    "source": (row.get("来源") or "").strip(),
                }
            )
    return [record for record in records if not is_test_resource_record(record)]


def questionnaire_date(row: dict[str, str]) -> str:
    submitted = parse_datetime_text(row.get("提交时间"))
    if submitted:
        return submitted.strftime("%Y-%m-%d %H:%M:%S")
    imported = parse_datetime_text(row.get("导入日期"))
    if imported:
        return imported.strftime("%Y-%m-%d %H:%M:%S")
    return str(row.get("提交时间") or row.get("导入日期") or "").strip()


def questionnaire_store(row: dict[str, str]) -> str:
    return normalize_store_name(row.get("门店") or row.get("问卷名称") or row.get("来源文件"))


def load_questionnaire_records() -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    raw_export_submissions = load_raw_export_submission_index()
    for row in read_sheet_rows(QUESTIONNAIRE_MASTER_FILE):
        store_name = questionnaire_store(row)
        customer_name = (row.get("姓名") or "").strip()
        contact = (row.get("联系方式") or "").strip()
        normalized_contact = normalize_contact(contact)
        dt = raw_export_submissions.get((store_name, customer_name, normalized_contact))
        if not dt:
            dt = raw_export_submissions.get(("", customer_name, normalized_contact))
        if not dt:
            dt = questionnaire_date(row)
        if not dt.startswith(MONTH_KEY):
            continue
        records.append(
            {
                "created_at": dt,
                "store_name": store_name,
                "customer_name": customer_name,
                "contact": contact,
                "source_channel": normalize_channel(row.get("来源渠道")),
                "goal": summarize_goal(row.get("训练目标")),
            }
        )
    return [record for record in records if not is_test_resource_record(record)]


def questionnaire_match_for_task(record: dict[str, str], tasks: list[dict[str, str]]) -> dict[str, str] | None:
    record_phone = normalize_contact(record.get("contact", ""))
    record_name = record.get("customer_name", "")
    record_store = record.get("store_name", "")
    if not record_phone or not record_name:
        return None

    task_sources = {normalize_channel(task.get("source")) for task in tasks if task.get("source")}
    same_store_candidates = [
        row
        for row in load_questionnaire_records()
        if row.get("store_name") == record_store
        and row.get("customer_name") == record_name
        and normalize_contact(row.get("contact", "")) == record_phone
    ]
    candidates = same_store_candidates
    if not candidates:
        candidates = [
            row
            for row in load_questionnaire_records()
            if row.get("customer_name") == record_name
            and normalize_contact(row.get("contact", "")) == record_phone
        ]
    if not candidates:
        return None
    source_matches = [row for row in candidates if row.get("source_channel") in task_sources]
    chosen = source_matches[0] if source_matches else candidates[0]
    return chosen


def _name_fuzzy_match(a: str, b: str) -> bool:
    """姓名模糊匹配：完全相同、或一方包含另一方、或相似度>=0.8。"""
    if not a or not b:
        return False
    if a == b:
        return True
    if a in b or b in a:
        return True
    import difflib
    ratio = difflib.SequenceMatcher(None, a, b).ratio()
    return ratio >= 0.8


def resource_matches_task(resource: dict[str, str], task: dict[str, str]) -> bool:
    if resource["store_name"] != task["store_name"]:
        return False

    resource_contact_raw = resource.get("contact", "")
    task_contact_raw = task.get("contact", "")
    resource_contact = normalize_contact(resource_contact_raw)
    task_contact = normalize_contact(task_contact_raw)

    # 手机号优先：双方都有手机号时严格匹配
    if resource_contact and task_contact:
        return resource_contact == task_contact

    # 体验课记录没有手机号，允许姓名模糊匹配
    if task.get("action") == "trial_record":
        return _name_fuzzy_match(
            resource.get("customer_name", ""),
            task.get("customer_name", ""),
        )

    # 非体验课但联系方式不一致：不匹配
    if resource_contact_raw and task_contact_raw:
        return False

    return resource.get("customer_name", "") == task.get("customer_name", "")


def unique_join(values: list[str]) -> str:
    merged: list[str] = []
    for value in values:
        text = (value or "").strip()
        if text and text not in merged:
            merged.append(text)
    return "、".join(merged)


def split_coach_names(value: str) -> list[str]:
    text = (value or "").strip()
    if not text or text == "-":
        return []
    for sep in ("，", ",", "/", "、", "；", ";"):
        text = text.replace(sep, "、")
    names: list[str] = []
    for part in text.split("、"):
        name = part.strip()
        if name and name != "-" and name not in names:
            names.append(name)
    return names


def should_create_supplement_resource(task: dict[str, str]) -> bool:
    if task["action"] == "trial_record":
        return True
    source = task.get("source", "")
    return any(keyword in source for keyword in MONTHLY_OFFLINE_KEYWORDS + ONLINE_CHANNEL_KEYWORDS)


def supplement_monthly_records(records: list[dict[str, str]], task_records: list[dict[str, str]]) -> list[dict[str, str]]:
    supplemented = list(records)
    existing_keys = {dedupe_key(record) for record in supplemented}
    existing_identity_keys = {
        (
            record.get("store_name", ""),
            record.get("customer_name", ""),
            normalize_contact(record.get("contact", "")),
        )
        for record in supplemented
        if record.get("customer_name") and normalize_contact(record.get("contact", ""))
    }
    # Name-only keys for matching trial records without phone
    existing_name_keys = {
        (record.get("store_name", ""), record.get("customer_name", ""))
        for record in supplemented
        if record.get("customer_name")
    }
    grouped_tasks: dict[tuple[str, str, str], list[dict[str, str]]] = defaultdict(list)

    for task in task_records:
        if not should_create_supplement_resource(task):
            continue
        key = (task["store_name"], task["customer_name"], normalize_contact(task["contact"]))
        grouped_tasks[key].append(task)

    for key, tasks in grouped_tasks.items():
        store_name, customer_name, _contact_key = key
        contact = next((task["contact"] for task in tasks if task.get("contact")), "")
        identity_key = (store_name, customer_name, normalize_contact(contact))
        name_key = (store_name, customer_name)
        # For trial records without phone, match by name only to avoid duplicates
        is_trial_no_phone = all(task["action"] == "trial_record" for task in tasks) and not contact
        if key in existing_keys or identity_key in existing_identity_keys or not customer_name:
            continue
        if is_trial_no_phone and name_key in existing_name_keys:
            continue
            continue
        if is_store_name(customer_name):
            continue
        source = next((task["source"] for task in tasks if task.get("source")), "图片识别")
        supplemented.append(
            {
                "month": MONTH_KEY,
                "store_name": store_name,
                "customer_name": customer_name,
                "contact": contact,
                "source_channel": normalize_channel(source),
                "source_type": daily_channel_bucket(normalize_channel(source)),
                "monthly_channel_type": monthly_channel_bucket(normalize_channel(source)),
                "goal": "图片识别补录",
                "owner_name": normalize_owner("", source),
                "status": "已完成首联",
                "remark": "由图片识别补充到月度资源",
                "created_at": max(task["date"] for task in tasks),
            }
        )
        existing_keys.add(key)
        if identity_key[1]:
            existing_identity_keys.add(identity_key)

    return supplemented


def enrich_monthly_records(records: list[dict[str, str]], task_records: list[dict[str, str]]) -> list[dict[str, str]]:
    enriched: list[dict[str, str]] = []
    for record in records:
        matches = [task for task in task_records if resource_matches_task(record, task)]
        trial_matches = [task for task in matches if task["action"] == "trial_record"]
        deal_matches = [task for task in matches if task["action"] == "create_member_and_bind_card"]
        questionnaire_override = questionnaire_match_for_task(record, deal_matches)
        display_record = {**record}
        if questionnaire_override:
            display_record.update(
                {
                    "created_at": questionnaire_override.get("created_at") or display_record.get("created_at"),
                    "store_name": questionnaire_override.get("store_name") or display_record.get("store_name"),
                    "source_channel": questionnaire_override.get("source_channel") or display_record.get("source_channel"),
                    "goal": questionnaire_override.get("goal") or display_record.get("goal"),
                }
            )
        source_form = record.get("source_form", "")
        source_channel = record.get("source_channel", "")
        self_reported_trial = source_form == "体验课记录" or source_channel.startswith("体验课-")

        arrival = bool(trial_matches or deal_matches or self_reported_trial)
        deal = bool(deal_matches)
        coach_name = unique_join(
            [task["coach_name"] for task in trial_matches] or [task["coach_name"] for task in deal_matches]
        )
        if not coach_name and self_reported_trial and record.get("owner_name") != "前台池":
            coach_name = record.get("owner_name", "")
        card_names = unique_join([task["card_name"] for task in deal_matches])

        if trial_matches and deal_matches:
            arrival_basis = "已识别体验课记录 + 卡种录入"
        elif deal_matches:
            arrival_basis = "已识别卡种录入，视为体验成功到店"
        elif trial_matches:
            arrival_basis = "已识别体验课记录，视为已到店"
        elif self_reported_trial:
            arrival_basis = "资源表已标记体验课记录，视为已到店"
        else:
            arrival_basis = "暂未识别到店动作"

        detail_remark = record["remark"] or "-"
        if card_names:
            detail_remark = f"{detail_remark}；成交卡种：{card_names}" if detail_remark != "-" else f"成交卡种：{card_names}"

        enriched.append(
            {
                **display_record,
                "experience_coach": coach_name or "-",
                "arrived": "已到店" if arrival else "未到店",
                "dealed": "已成交" if deal else "未成交",
                "arrival_basis": arrival_basis,
                "detail_remark": detail_remark,
            }
        )
    return enriched


def build_daily_summary(records: list[dict[str, str]]) -> list[list[str]]:
    total = len(records)
    contacted = total
    high_intent = 0
    pending = 0
    contacted_rate = "首联率 100%"
    high_intent_rate = f"占今日 {high_intent / total * 100:.1f}%" if total else "占今日 0%"
    pending_note = "问卷星资源默认完成首联"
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
    if total:
        return [["已完成首联", total, "问卷星资源默认完成首联"]]
    return [["已完成首联", 0, "今日暂无新增资源"]]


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
    arrived = sum(1 for record in records if record["arrived"] == "已到店")
    deals = sum(1 for record in records if record["dealed"] == "已成交")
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
        rate = "100.0%" if count else "0.0%"
        rows.append([store_name, str(count), share, rate])
    return rows


def build_monthly_channel_rows(records: list[dict[str, str]]) -> list[list[str]]:
    total = len(records)
    grouped = Counter(record["monthly_channel_type"] for record in records)
    notes = {
        "线上咨询": "问卷 / 点评 / 线上线索",
        "线下咨询": "图片识别来源为来访、到店参观、到访等",
        "转介绍": "老带新与熟客推荐",
    }
    rows = [
        [channel, str(count), f"{count / total * 100:.1f}%" if total else "0.0%", notes.get(channel, "-")]
        for channel, count in grouped.most_common()
    ]
    return rows or [["线上咨询", "0", "0.0%", "本月暂无新增资源"]]


def build_monthly_coach_trial_rate_rows(records: list[dict[str, str]]) -> list[list[str]]:
    grouped: dict[tuple[str, str], dict[str, object]] = defaultdict(
        lambda: {"trials": 0, "deals": 0, "customers": []}
    )
    for record in records:
        coaches = split_coach_names(record.get("experience_coach", ""))
        if not coaches:
            continue
        store_name = record.get("store_name", "未识别门店")
        customer_name = record.get("customer_name", "-")
        is_trial = record.get("arrived") == "已到店"
        is_deal = record.get("dealed") == "已成交"
        if not is_trial and not is_deal:
            continue
        for coach in coaches:
            bucket = grouped[(coach, store_name)]
            if is_trial or is_deal:
                bucket["trials"] = int(bucket["trials"]) + 1
            if is_deal:
                bucket["deals"] = int(bucket["deals"]) + 1
            if customer_name and customer_name not in bucket["customers"]:
                bucket["customers"].append(customer_name)

    rows: list[list[str]] = []
    for (coach, store_name), stat in sorted(
        grouped.items(),
        key=lambda item: (
            -int(item[1]["trials"]),
            -int(item[1]["deals"]),
            item[0][1],
            item[0][0],
        ),
    ):
        trials = int(stat["trials"])
        deals = int(stat["deals"])
        rate = f"{deals / trials * 100:.1f}%" if trials else "0.0%"
        customers = "、".join(stat["customers"]) if stat["customers"] else "-"
        rows.append([coach, store_name, str(trials), str(deals), rate, customers])

    return rows or [["-", "双店汇总", "0", "0", "0.0%", "本月暂无体验课记录"]]


def build_monthly_detail_rows(records: list[dict[str, str]]) -> list[list[str]]:
    rows = [
        [
            (record.get("created_at") or MONTH_KEY)[:10],
            record["store_name"],
            record["customer_name"],
            record["source_channel"],
            record["owner_name"],
            record["experience_coach"],
            record["arrived"],
            record["dealed"],
            record["arrival_basis"],
            record["detail_remark"],
        ]
        for record in sorted(
            records,
            key=lambda item: (
                item["store_name"],
                0 if item["arrived"] == "已到店" else 1,
                0 if item["dealed"] == "已成交" else 1,
                item["customer_name"],
            ),
        )
    ]
    return rows or [[MONTH_KEY, "双店汇总", "-", "-", "-", "-", "未到店", "未成交", "本月暂无新增资源", "-"]]


def build_monthly_detail_daily_view_rows(records: list[dict[str, str]]) -> list[list[str]]:
    """月度记录按每日明细表格式输出：日期|门店|姓名|来源|意向|跟进人|状态|备注。
    供前端每日资源明细按日期过滤时使用，避免列错位。"""
    rows = [
        [
            (record.get("created_at") or MONTH_KEY)[:10],
            record["store_name"],
            record["customer_name"],
            record["source_channel"],
            record.get("goal", "-"),    # 意向（训练目标）
            record["owner_name"],       # 跟进人
            record["arrived"],          # 状态（已到店/未到店）
            record["arrival_basis"],    # 备注（到店依据）
        ]
        for record in sorted(
            records,
            key=lambda item: (
                item.get("created_at") or MONTH_KEY,
                item["store_name"],
                item["customer_name"],
            ),
        )
    ]
    return rows


def build_payload() -> dict[str, object]:
    display_date = latest_daily_date()
    daily = daily_records_for_date(display_date)
    task_records = monthly_task_records()
    monthly_raw = smart_dedupe_monthly(supplement_monthly_records(monthly_records(), task_records))
    monthly = enrich_monthly_records(monthly_raw, task_records)

    daily_store_rows = build_daily_store_rows(daily)
    monthly_store_rows = build_monthly_store_rows(monthly)
    daily_totals_by_store = {row[0]: int(row[4]) for row in daily_store_rows}
    leading_store = max(daily_totals_by_store.items(), key=lambda item: item[1])[0] if daily_totals_by_store else "双店暂无新增"
    low_store = min(daily_totals_by_store.items(), key=lambda item: item[1])[0] if daily_totals_by_store else "双店暂无新增"

    return {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "today_date": display_date,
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
        "monthlyStores": monthly_store_rows,
        "monthlyChannels": build_monthly_channel_rows(monthly),
        "monthlyCoachTrialRates": build_monthly_coach_trial_rate_rows(monthly),
        "monthlyDetails": build_monthly_detail_rows(monthly),
        "monthlyDetailsDailyView": build_monthly_detail_daily_view_rows(monthly),
        "admin": {
            "today_total": len(daily),
            "month_total": len(monthly),
            "stores": {
                row[0]: {
                    "today": int(next((daily_row[4] for daily_row in daily_store_rows if daily_row[0] == row[0]), 0)),
                    "month": int(row[1]),
                }
                for row in monthly_store_rows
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
        rows.append(["月度明细", row[2], row[1], row[6], row[8]])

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
    rows.extend([[], ["月度资源明细"], ["月份", "门店", "姓名", "来源", "负责人", "体验教练", "到店", "成交", "到店依据", "备注"]])
    rows.extend(payload.get("monthlyDetails", []))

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
