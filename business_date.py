from __future__ import annotations

import re
from datetime import date, timedelta


_WEEKDAY_MAP = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}


def normalize_business_date(value: object, fallback_year: int | None = None) -> str:
    text = str(value or "").strip()
    if not text:
        return ""

    full_match = re.search(r"(20\d{2})[-/年](\d{1,2})[-/月](\d{1,2})[日号]?", text)
    if full_match:
        year, month, day = (int(part) for part in full_match.groups())
        return f"{year:04d}-{month:02d}-{day:02d}"

    month_match = re.search(r"(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]", text)
    if month_match:
        year = fallback_year or date.today().year
        month, day = (int(part) for part in month_match.groups())
        return f"{year:04d}-{month:02d}-{day:02d}"

    return ""


def infer_weekday_date(text: str, upload_date: date) -> str:
    """
    解析微信"星期X HH:MM"时间戳，返回相对于 upload_date 最近的那个星期X日期。
    微信在同一周内超过一天时显示星期X，因此目标日期一定早于 upload_date。
    """
    m = re.search(r"星期([一二三四五六日天])\s*\d{1,2}:\d{2}", text)
    if not m:
        return ""
    target_wd = _WEEKDAY_MAP[m.group(1)]
    delta = (upload_date.weekday() - target_wd) % 7
    if delta == 0:
        delta = 7  # 同一天不算当天，往前推一整周
    result = upload_date - timedelta(days=delta)
    return result.strftime("%Y-%m-%d")


def infer_business_date(
    row_date: object,
    raw_text: object = "",
    fallback_year: int | None = None,
    upload_date: date | None = None,
) -> str:
    text = str(raw_text or "").strip()

    # 优先：完整日期或月日格式
    result = normalize_business_date(text, fallback_year=fallback_year)
    if result:
        return result

    # 次选：星期X 相对推算（需要 upload_date 锚点）
    if upload_date:
        result = infer_weekday_date(text, upload_date)
        if result:
            return result

    # 兜底：row_date 字段 或 上传日期
    return (
        normalize_business_date(row_date, fallback_year=fallback_year)
        or str(row_date or "").strip()
    )
