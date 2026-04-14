from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from coach_config import COACH_MAP, normalize_coach, normalize_store
from store_utils import detect_store

def extract_text_from_image(path: str) -> str:
    # 懒加载 image_parser（含 PaddleOCR），避免 build 时触发 OCR 导入
    from image_parser import extract_text_from_image as _fn
    return _fn(path)

TARGET_KEYWORDS = (
    "业绩目标",
    "本月目标",
    "当月目标",
    "月目标",
    "目标业绩",
)

DATE_BLOCK_RE = re.compile(r"(?P<month>\d{1,2})月(?P<day>\d{1,2})日工作数据")
TARGET_LINE_RE = re.compile(
    r"(?:当月业绩目标|本月业绩目标|月业绩目标|业绩目标|月目标)\s*[:：]\s*(?P<value>[0-9]+(?:\.[0-9]+)?(?:[wW](?:\+)?)?)"
)
PLAIN_TARGET_RE = re.compile(r"(?P<value>[0-9]+(?:\.[0-9]+)?(?:[wW](?:\+)?)?)")


def normalize_text(text: str | None) -> str:
    clean = (text or "").replace("\r", "\n")
    clean = re.sub(r"(?<=[\u4e00-\u9fff])[ \t\u3000]+(?=[\u4e00-\u9fff])", "", clean)
    clean = clean.replace("当月业绩目际", "当月业绩目标")
    clean = clean.replace("当月业绩目杯", "当月业绩目标")
    clean = clean.replace("4月9白工作数据", "4月9日工作数据")
    return clean.strip()


def has_target_keyword(text: str | None) -> bool:
    clean = normalize_text(text)
    return any(keyword in clean for keyword in TARGET_KEYWORDS)


def parse_amount(text: str | None) -> float | None:
    clean = normalize_text(text).replace(",", "")
    if not clean:
        return None

    match = TARGET_LINE_RE.search(clean)
    if not match:
        match = PLAIN_TARGET_RE.search(clean)
    if not match:
        return None

    value = match.group("value").strip().lower()
    if value.endswith("+"):
        value = value[:-1]
    if value.endswith("w"):
        try:
            return float(value[:-1]) * 10000
        except ValueError:
            return None
    try:
        return float(value)
    except ValueError:
        return None


def find_coaches(text: str | None) -> list[str]:
    clean = normalize_text(text)
    found: list[str] = []
    aliases = sorted(set(COACH_MAP.keys()) | set(COACH_MAP.values()), key=len, reverse=True)
    for alias in aliases:
        if alias and alias in clean:
            coach = normalize_coach(alias)
            if coach and coach not in found:
                found.append(coach)

    return found


def detect_store_name(text: str | None) -> str:
    detected = detect_store(normalize_text(text), default="")
    return normalize_store(detected or "", default="")


def resolve_text(raw_text: str | None, image_path: str | None) -> str:
    clean = normalize_text(raw_text)
    if clean:
        return clean
    if image_path:
        image_file = Path(image_path)
        if not image_file.is_absolute():
            image_file = Path(__file__).resolve().parent / image_file
        if not image_file.exists():
            return ""
        try:
            return normalize_text(extract_text_from_image(str(image_file)))
        except Exception:
            return ""
    return ""




def is_probable_coach_line(line: str) -> bool:
    clean = normalize_text(line)
    if not clean or len(clean) > 8:
        return False
    if any(ch.isdigit() for ch in clean):
        return False
    if any(mark in clean for mark in (":", "?", "/")):
        return False
    for keyword in TARGET_KEYWORDS + ("????", "????", "????", "???", "?????", "????", "?????", "?????"):
        if keyword in clean:
            return False
    return True

def extract_report_date(text: str, observed_at: str | None) -> str:
    match = DATE_BLOCK_RE.search(text)
    if match:
        base_year = (observed_at or datetime.now().strftime("%Y-%m-%d"))[:4]
        month = int(match.group("month"))
        day = int(match.group("day"))
        return f"{base_year}-{month:02d}-{day:02d}"
    return (observed_at or "")[:10]


def split_blocks(lines: list[str]) -> list[tuple[str | None, list[str]]]:
    blocks: list[tuple[str | None, list[str]]] = []
    current_coach: str | None = None
    current_lines: list[str] = []

    for line in lines:
        coach_candidates = find_coaches(line)
        is_date_line = bool(DATE_BLOCK_RE.search(line))

        if coach_candidates and not is_date_line and is_probable_coach_line(line):
            if current_lines:
                blocks.append((current_coach, current_lines))
                current_lines = []
            current_coach = coach_candidates[0]
            continue

        if is_date_line and current_lines:
            blocks.append((current_coach, current_lines))
            current_lines = []

        current_lines.append(line)

    if current_lines:
        blocks.append((current_coach, current_lines))
    return blocks


def extract_target_entries(
    raw_text: str | None,
    image_path: str | None = None,
    observed_at: str | None = None,
) -> list[dict[str, object]]:
    text = resolve_text(raw_text, image_path)
    if not has_target_keyword(text):
        return []

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    entries: list[dict[str, object]] = []
    store_name = detect_store_name(text)

    for sequence, (coach_hint, block_lines) in enumerate(split_blocks(lines), start=1):
        block_text = "\n".join(block_lines)
        if not has_target_keyword(block_text):
            continue

        coach = coach_hint
        if not coach:
            coach_candidates = find_coaches(block_text)
            coach = coach_candidates[0] if coach_candidates else None
        if not coach:
            continue

        amount = parse_amount(block_text)
        if amount is None:
            continue

        report_date = extract_report_date(block_text, observed_at)
        entries.append(
            {
                "coach": coach,
                "store_name": detect_store_name(block_text) or store_name,
                "target_revenue": amount,
                "observed_at": observed_at or "",
                "report_date": report_date,
                "image_path": image_path or "",
                "raw_text": text,
                "sequence": sequence,
            }
        )

    return entries


def summarize_targets(
    entries: list[dict[str, object]],
    coach_store_hints: dict[str, str] | None = None,
) -> dict[str, object]:
    coach_store_hints = coach_store_hints or {}
    latest_by_coach_day: dict[tuple[str, str], dict[str, object]] = {}

    def sort_key(value: dict[str, object]) -> tuple[str, str, int]:
        report_date = str(value.get("report_date") or "")
        observed = str(value.get("observed_at") or "")
        sequence = int(value.get("sequence") or 0)
        return report_date, observed, sequence

    for entry in sorted(entries, key=sort_key):
        coach = str(entry.get("coach") or "").strip()
        report_date = str(entry.get("report_date") or "").strip()
        if not coach:
            continue
        latest_by_coach_day[(coach, report_date)] = entry

    latest_by_coach: dict[str, dict[str, object]] = {}
    for entry in sorted(latest_by_coach_day.values(), key=sort_key):
        coach = str(entry.get("coach") or "").strip()
        latest_by_coach[coach] = entry

    store_totals: dict[str, float] = defaultdict(float)
    coach_rows: list[list[str]] = []
    for coach, entry in sorted(latest_by_coach.items()):
        amount = float(entry.get("target_revenue") or 0)
        store_name = str(entry.get("store_name") or "").strip() or coach_store_hints.get(coach, "") or "未识别门店"
        if store_name != "未识别门店":
            store_totals[store_name] += amount
        coach_rows.append(
            [
                coach,
                store_name,
                f"{amount:.0f}",
                str(entry.get("report_date") or entry.get("observed_at") or ""),
                str(entry.get("image_path") or "群内工作数据截图"),
            ]
        )

    return {
        "coach_rows": coach_rows,
        "store_totals": dict(store_totals),
        "source_count": len(entries),
        "captured_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
