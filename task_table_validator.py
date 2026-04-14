from __future__ import annotations

import argparse
import shutil
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterable

from openpyxl import load_workbook


OUTPUT_DIR = Path("output")
BACKUP_DIR = OUTPUT_DIR / "task_table_backups"

BUSINESS_FIELDS = [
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
    "原始文字",
]

SUSPECT_FIELDS = [
    "业务日期",
    "会员",
    "卡名",
    "金额",
    "动作",
    "来源",
]

CORRECTION_KEYWORDS = [
    "电话号码有误",
    "电话有误",
    "号码有误",
    "上面那个电话号码有误",
    "上面那个电话有误",
]


@dataclass
class ValidationResult:
    duplicate_rows: list[int]
    suspect_groups: list[list[int]]
    backup_path: Path | None = None


def normalize_value(value: object) -> str:
    text = "" if value is None else str(value).strip()
    return " ".join(text.split())


def normalize_amount(value: object) -> str:
    text = normalize_value(value).replace(",", "")
    if not text:
        return ""
    try:
        return f"{float(text):.2f}"
    except ValueError:
        return text


def row_key(row: dict[str, object], fields: Iterable[str]) -> tuple[str, ...]:
    values: list[str] = []
    for field in fields:
        value = row.get(field)
        if field == "业务日期" and not normalize_value(value):
            value = row.get("日期")
        if field == "金额":
            values.append(normalize_amount(value))
        else:
            values.append(normalize_value(value))
    return tuple(values)


def read_task_sheet(path: Path) -> tuple[object, object, list[str], list[tuple[int, dict[str, object]]]]:
    workbook = load_workbook(path)
    sheet = workbook.active
    values = list(sheet.iter_rows(values_only=True))
    if not values:
        return workbook, sheet, [], []

    headers = [normalize_value(cell) for cell in values[0]]
    rows: list[tuple[int, dict[str, object]]] = []
    for row_index, raw_row in enumerate(values[1:], start=2):
        if not raw_row or not any(normalize_value(value) for value in raw_row):
            continue
        row = {
            headers[index]: raw_row[index]
            for index in range(min(len(headers), len(raw_row)))
            if headers[index]
        }
        rows.append((row_index, row))
    return workbook, sheet, headers, rows


def validate_task_file(path: Path, fix: bool = False) -> ValidationResult:
    workbook, sheet, _headers, rows = read_task_sheet(path)

    seen_business: dict[tuple[str, ...], int] = {}
    duplicate_rows: list[int] = []
    suspect_buckets: dict[tuple[str, ...], list[int]] = defaultdict(list)

    for row_index, row in rows:
        business_key = row_key(row, BUSINESS_FIELDS)
        if business_key in seen_business:
            duplicate_rows.append(row_index)
        else:
            seen_business[business_key] = row_index

        suspect_key = row_key(row, SUSPECT_FIELDS)
        if any(suspect_key):
            suspect_buckets[suspect_key].append(row_index)

    suspect_groups = [
        row_indexes
        for row_indexes in suspect_buckets.values()
        if len(row_indexes) > 1 and not all(index in duplicate_rows for index in row_indexes[1:])
    ]

    backup_path: Path | None = None
    if fix and duplicate_rows:
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        backup_path = BACKUP_DIR / f"{path.stem}.before_validator{path.suffix}"
        shutil.copyfile(path, backup_path)
        for row_index in sorted(duplicate_rows, reverse=True):
            sheet.delete_rows(row_index, 1)
        workbook.save(path)

    return ValidationResult(
        duplicate_rows=duplicate_rows,
        suspect_groups=suspect_groups,
        backup_path=backup_path,
    )


def is_correction_row(row: dict[str, object]) -> bool:
    raw_text = normalize_value(row.get("原始文字"))
    return any(keyword in raw_text for keyword in CORRECTION_KEYWORDS)


def apply_corrections(path: Path) -> list[tuple[int, int]]:
    workbook, sheet, _headers, rows = read_task_sheet(path)
    by_suspect: dict[tuple[str, ...], list[tuple[int, dict[str, object]]]] = defaultdict(list)
    for row_index, row in rows:
        by_suspect[row_key(row, SUSPECT_FIELDS)].append((row_index, row))

    replacements: list[tuple[int, int]] = []
    for group in by_suspect.values():
        correction_rows = [(idx, row) for idx, row in group if is_correction_row(row)]
        if len(group) < 2 or len(correction_rows) != 1:
            continue
        correction_idx, correction_row = correction_rows[0]
        for row_index, row in group:
            if row_index == correction_idx:
                continue
            same_business = (
                normalize_value(row.get("日期")) == normalize_value(correction_row.get("日期"))
                and normalize_value(row.get("会员")) == normalize_value(correction_row.get("会员"))
                and normalize_value(row.get("卡名")) == normalize_value(correction_row.get("卡名"))
                and normalize_amount(row.get("金额")) == normalize_amount(correction_row.get("金额"))
                and normalize_value(row.get("动作")) == normalize_value(correction_row.get("动作"))
            )
            if same_business:
                replacements.append((row_index, correction_idx))

    if replacements:
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        backup_path = BACKUP_DIR / f"{path.stem}.before_corrections{path.suffix}"
        shutil.copyfile(path, backup_path)
        for row_index, _correction_idx in sorted(replacements, reverse=True):
            sheet.delete_rows(row_index, 1)
        workbook.save(path)

    return replacements


def task_file_for_date(day: str) -> Path:
    return OUTPUT_DIR / f"daily_tasks_{day}.xlsx"


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate LATTE daily task Excel rows.")
    parser.add_argument("--date", default=date.today().isoformat(), help="YYYY-MM-DD, defaults to today.")
    parser.add_argument("--fix", action="store_true", help="Delete exact duplicate business rows.")
    parser.add_argument("--apply-corrections", action="store_true", help="Apply explicit correction rows such as phone-number fixes.")
    args = parser.parse_args()

    path = task_file_for_date(args.date)
    if not path.exists():
        print(f"[validator] missing file: {path}")
        return 1

    result = validate_task_file(path, fix=args.fix)
    corrections = apply_corrections(path) if args.apply_corrections else []
    print(f"[validator] file: {path}")
    print(f"[validator] exact duplicate rows: {result.duplicate_rows or 'none'}")
    if result.backup_path:
        print(f"[validator] backup: {result.backup_path}")
    if result.suspect_groups:
        print("[validator] suspect duplicate groups, please review manually:")
        for group in result.suspect_groups:
            print(f"  rows {group}")
    else:
        print("[validator] suspect duplicate groups: none")
    if corrections:
        print("[validator] applied correction replacements:")
        for old_row, correction_row in corrections:
            print(f"  removed row {old_row}, kept correction row {correction_row}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
