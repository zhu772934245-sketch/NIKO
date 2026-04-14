from __future__ import annotations

from pathlib import Path
from typing import Iterable

from openpyxl import Workbook, load_workbook


def ensure_workbook(file_path: Path, headers: list[str], sheet_name: str = "Sheet"):
    if file_path.exists():
        workbook = load_workbook(file_path)
        worksheet = workbook.active
        return workbook, worksheet

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = sheet_name
    worksheet.append(headers)
    return workbook, worksheet


def overwrite_rows(file_path: Path, headers: list[str], rows: Iterable[list], sheet_name: str = "Sheet") -> Path:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = sheet_name
    worksheet.append(headers)
    for row in rows:
        worksheet.append(list(row))
    workbook.save(file_path)
    return file_path


def read_rows(file_path: Path) -> list[dict]:
    if not file_path.exists():
        return []

    workbook = load_workbook(file_path)
    worksheet = workbook.active
    rows = list(worksheet.iter_rows(values_only=True))
    if not rows:
        return []

    headers = [str(cell) if cell is not None else "" for cell in rows[0]]
    result = []
    for row in rows[1:]:
        result.append({headers[idx]: row[idx] for idx in range(len(headers))})
    return result
