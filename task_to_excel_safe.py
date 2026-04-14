from datetime import datetime
from pathlib import Path

from openpyxl import Workbook, load_workbook

from business_date import infer_business_date, normalize_business_date
from dedupe_registry import find_processed_task
from task_table_validator import BUSINESS_FIELDS, row_key as validator_row_key

OUTPUT_DIR = Path("output")
OUTPUT_DIR.mkdir(exist_ok=True)

HEADERS = [
    "日期",
    "业务日期",
    "教练",
    "会员",
    "手机号",
    "卡名",
    "金额",
    "动作",
    "天数",
    "店铺",
    "来源",
    "问卷匹配",
    "图片路径",
    "原始文字",
]


def _create_workbook():
    wb = Workbook()
    ws = wb.active
    ws.title = "每日任务"
    ws.append(HEADERS)
    return wb, ws


def _open_workbook(file_path: Path):
    if file_path.exists():
        wb = load_workbook(file_path)
        ws = wb.active
        _ensure_headers(ws)
        return wb, ws
    wb, ws = _create_workbook()
    _ensure_headers(ws)
    return wb, ws


def _ensure_headers(ws):
    existing = ["" if cell.value is None else str(cell.value).strip() for cell in ws[1]]
    if not existing or not any(existing):
        ws.delete_rows(1, 1)
        ws.append(HEADERS)
        return

    for index, header in enumerate(HEADERS, start=1):
        if header in existing:
            continue
        ws.insert_cols(index, 1)
        ws.cell(row=1, column=index).value = header
        existing.insert(index - 1, header)


def _row_key(values) -> tuple[str, ...]:
    return tuple("" if value is None else str(value).strip() for value in values)


def _business_row(headers, values) -> dict[str, object]:
    return {
        str(headers[index]).strip(): values[index]
        for index in range(min(len(headers), len(values)))
        if headers[index]
    }


def append_task_to_excel(task: dict):
    processed = find_processed_task(task)
    if processed:
        return f"SKIPPED_DUPLICATE:{processed.get('processed_at', '')}"

    today = datetime.now().strftime("%Y-%m-%d")
    business_date = (
        normalize_business_date(task.get("business_date"))
        or normalize_business_date(task.get("trial_date"))
        or normalize_business_date(task.get("uploaded_at"))
        or infer_business_date(today, task.get("raw_text"))
        or today
    )
    base_path = OUTPUT_DIR / f"daily_tasks_{business_date}.xlsx"
    row = [
        business_date,
        business_date,
        task.get("coach"),
        task.get("member_name"),
        task.get("phone"),
        task.get("card_name"),
        task.get("amount"),
        task.get("action"),
        task.get("days"),
        task.get("store"),
        task.get("source"),
        task.get("wjx_match", ""),   # 问卷匹配结果
        task.get("image_path"),
        task.get("raw_text"),
    ]

    candidates = [base_path]
    retry_name = f"daily_tasks_{business_date}_retry_{datetime.now().strftime('%H%M%S')}.xlsx"
    candidates.append(OUTPUT_DIR / retry_name)

    last_error = None
    for file_path in candidates:
        try:
            wb, ws = _open_workbook(file_path)
            exact_row_key = _row_key(row)
            headers = [cell.value for cell in ws[1]]
            new_business_key = validator_row_key(_business_row(headers, row), BUSINESS_FIELDS)
            for existing in ws.iter_rows(min_row=2, values_only=True):
                if _row_key(existing[:len(row)]) == exact_row_key:
                    return f"SKIPPED_EXCEL_DUPLICATE:{file_path}"
                if validator_row_key(_business_row(headers, existing), BUSINESS_FIELDS) == new_business_key:
                    return f"SKIPPED_BUSINESS_DUPLICATE:{file_path}"
            ws.append(row)
            wb.save(file_path)
            return str(file_path)
        except PermissionError as exc:
            last_error = exc

    raise PermissionError(f"Excel 文件被占用，无法写入: {base_path}") from last_error
