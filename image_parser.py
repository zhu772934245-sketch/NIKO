import os
os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
os.environ["FLAGS_use_mkldnn"] = "0"
os.environ["FLAGS_enable_pir_api"] = "0"

from pathlib import Path
from typing import Dict, Any
import re
import time

from paddleocr import PaddleOCR

from business_date import normalize_business_date, infer_business_date
from store_utils import detect_store
from coach_config import COACH_MAP, normalize_coach as _normalize_coach
from ai_parser import parse_by_ai, fix_task

_ocr = None

CARD_PATTERNS = [
    r"\u5e38\u89c4\d+\u6b21",
    r"\d+\u6b21\u5361",
    r"\u6708\u5361",
    r"\u5b63\u5361",
    r"\u534a\u5e74\u5361",
    r"\u5e74\u5361",
    r"\u79c1\u6559\u5361",
]

_CN_DAY_NUM = {
    "\u4e00": 1,
    "\u4e8c": 2,
    "\u4e24": 2,
    "\u4e09": 3,
    "\u56db": 4,
    "\u4e94": 5,
    "\u516d": 6,
    "\u4e03": 7,
    "\u516b": 8,
    "\u4e5d": 9,
    "\u5341": 10,
}


def get_ocr() -> PaddleOCR:
    global _ocr
    if _ocr is None:
        _ocr = PaddleOCR(
            lang="ch",
            device="cpu",
            enable_mkldnn=False,
            enable_cinn=False,
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
        )
    return _ocr


def read_sidecar_text(image_path: str) -> str:
    txt_path = Path(image_path).with_suffix(".txt")
    if not txt_path.exists():
        return ""
    return txt_path.read_text(encoding="utf-8").strip()


def extract_text_from_image(image_path: str, self_name: str | None = None) -> str:
    sidecar_text = read_sidecar_text(image_path)
    if sidecar_text:
        raw = sidecar_text
    else:
        result = None
        last_exc = None
        for attempt in range(1, 3):
            try:
                result = get_ocr().predict(image_path)
                break
            except Exception as exc:
                last_exc = exc
                if attempt < 2:
                    global _ocr
                    _ocr = None
                    time.sleep(1)

        if result is None:
            raise RuntimeError(
                "Image OCR failed after 2 retries and no sidecar .txt fallback was found."
            ) from last_exc

        lines = []
        for page in (result or []):
            rec_texts = page.get("rec_texts", []) if isinstance(page, dict) else []
            for text in rec_texts:
                text = str(text).strip()
                if text:
                    lines.append(text)
        raw = "\n".join(lines)

    if self_name:
        raw += f"\n[system note] right-side chat bubbles are sent by {self_name}."
    return raw


def normalize_text(text: str) -> str:
    return (
        (text or "")
        .replace("\t", " ")
        .replace("\u3000", " ")
        .strip()
    )


def _parse_cn_days_token(token: str) -> int | None:
    token = (token or "").strip()
    if not token:
        return None
    if token in _CN_DAY_NUM and token != "\u5341":
        return _CN_DAY_NUM[token]
    if token == "\u5341":
        return 10
    if "\u5341" not in token:
        return None

    left, right = token.split("\u5341", 1)
    left_val = 1 if left == "" else _CN_DAY_NUM.get(left)
    if left_val is None:
        return None
    if right == "":
        return left_val * 10
    right_val = _CN_DAY_NUM.get(right)
    if right_val is None:
        return None
    return left_val * 10 + right_val


TRIAL_KEYWORDS = re.compile(r"体验课情况|体验情况")


def detect_action(text: str) -> str | None:
    if re.search(r"(?:\u505c\u5361|鍋滃崱)", text):
        return "pause_card"
    if re.search(r"(?:\u5ef6\u671f|寤舵湡)", text):
        return "delay_card"

    # 体验课关键词优先，避免被收入标签误判
    if TRIAL_KEYWORDS.search(text):
        return "trial_record"

    has_phone = bool(re.search(r"1[3-9]\d{9}", text))
    has_card_label = bool(re.search(r"(?:\u5361\u79cd|\u5361\u540d|\u8bfe\u7a0b)\s*[:\uff1a]", text))
    has_amount_label = bool(re.search(r"(?:\u91d1\u989d|\u5b9e\u6536|金)\s*[:\uff1a]", text))
    has_name_label = bool(re.search(r"(?:\u59d3\u540d|\u4f1a\u5458)\s*[:\uff1a]", text))

    if has_card_label and has_amount_label and (has_phone or has_name_label):
        return "create_member_and_bind_card"

    if has_phone and has_amount_label and any(re.search(p, text) for p in CARD_PATTERNS):
        return "create_member_and_bind_card"

    if re.search(r"\u5f00\u5361|\u529e\u5361|\u7ed1\u5361|\u7eed\u5361", text):
        return "create_member_and_bind_card"

    return None


def detect_phone(text: str) -> str | None:
    m = re.search(r"1\d{10}", text)
    return m.group(0) if m else None


def detect_days(text: str) -> int | None:
    txt = text or ""

    m = re.search(r"(\d{1,3})\s*(?:\u5929|\u65e5|澶\?)", txt)
    if m:
        return int(m.group(1))

    m = re.search(r"(?:\u5929\u6570|\u5ef6\u671f\u5929\u6570|\u505c\u5361\u5929\u6570|澶╂暟|寤舵湡澶╂暟|鍋滃崱澶╂暟)\s*[:\uff1a]\s*(\d{1,3})", txt)
    if m:
        return int(m.group(1))

    m = re.search(
        r"(?:\u505c\u5361|\u5ef6\u671f|\u5361|鍋滃崱|寤舵湡|鍗\?)\s*[:\uff1a]?\s*(\d{1,3})(?!\d)(?!\s*(?:\u6b21|\u8282|\u5802|\u5143|\u5757|w|W))",
        txt,
    )
    if m:
        return int(m.group(1))

    if re.search(r"\u534a\s*\u4e2a?\s*\u6708", txt):
        return 15

    m = re.search(r"(\d{1,2})\s*\u4e2a?\s*\u6708", txt)
    if m:
        return int(m.group(1)) * 30

    m = re.search(r"(\d{1,2})\s*\u5468", txt)
    if m:
        return int(m.group(1)) * 7

    m = re.search(r"([\u4e00\u4e8c\u4e24\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d\u5341]{1,3})\s*\u4e2a?\s*\u6708", txt)
    if m:
        v = _parse_cn_days_token(m.group(1))
        if v:
            return v * 30

    m = re.search(r"([\u4e00\u4e8c\u4e24\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d\u5341]{1,3})\s*\u5468", txt)
    if m:
        v = _parse_cn_days_token(m.group(1))
        if v:
            return v * 7

    return None


def detect_amount(text: str) -> float | None:
    m = re.search(r"(?:\u91d1\u989d|\u5b9e\u6536)\s*[:\uff1a]\s*(\d+(?:\.\d+)?)", text)
    if m:
        return float(m.group(1))
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:\u5143|\u5757)", text)
    return float(m.group(1)) if m else None


def detect_coach_split(text: str) -> list[dict] | None:
    """
    Parse multi-coach split formats from amount notes, for example:
    - 3800(盟3 前7)
    - 3800(盟盟/前前 3/7)
    Returns: [{"coach": "...", "ratio": 0.x}, ...]
    """
    # Prefer searching in amount line
    m_line = re.search(r"(?:\u91d1\u989d|amount)\s*[:\uff1a]?[^\n]*", text, flags=re.IGNORECASE)
    search_text = m_line.group(0) if m_line else text

    # Bracket content: (...) or （...）
    m = re.search(r"[\(\uff08]([^\)\uff09]+)[\)\uff09]", search_text)
    if not m:
        return None
    inner = m.group(1).strip()
    if not inner:
        return None

    # Pattern A: "A/B/C 5/3/2" or "A/B/C 2.5/5/2.5" (N-way split)
    m2 = re.match(r"([\u4e00-\u9fa5A-Za-z]+(?:[/\u3001][\u4e00-\u9fa5A-Za-z]+)+)\s*[=＝]?\s*(\d+\.?\d*(?:[/\u3001]\d+\.?\d*)+)", inner)
    if m2:
        names = re.split(r"[/\u3001]", m2.group(1))
        ratios = [float(x) for x in re.split(r"[/\u3001]", m2.group(2))]
        if len(names) == len(ratios):
            total = sum(ratios)
            if total > 0:
                return [
                    {"coach": _normalize_coach(n), "ratio": round(r / total, 4)}
                    for n, r in zip(names, ratios)
                ]

    # Pattern B: "盟3 前7" / "洁7，3公司" (name+num or num+name)
    pairs = re.findall(r"([\u4e00-\u9fa5A-Za-z]+)\s*(\d+\.?\d*)|(\d+\.?\d*)\s*([\u4e00-\u9fa5A-Za-z]+)", inner)
    pairs = [(a or d, b or c) for a, b, c, d in pairs]
    if len(pairs) >= 2:
        total = sum(float(r) for _, r in pairs)
        if total > 0:
            return [
                {"coach": _normalize_coach(name), "ratio": round(float(r) / total, 4)}
                for name, r in pairs
            ]

    return None


def detect_card_name(text: str) -> str | None:
    m = re.search(
        r"(?:\u5361\u79cd|\u5361\u540d|\u8bfe\u7a0b|\u5361\u540d\u79f0)\s*[:\uff1a]\s*([^\n:：]+?)(?=\s*(?:\u91d1\u989d|\u6765\u6e90|\u6536\u6b3e|\u624b\u673a\u53f7|\u7535\u8bdd|$))",
        text,
    )
    if m:
        return m.group(1).strip()

    for pattern in CARD_PATTERNS:
        m = re.search(pattern, text)
        if m:
            return m.group(0)
    return None


def detect_member_name(text: str) -> str | None:
    matches = list(
        re.finditer(r"(?:\u4f1a\u5458|\u59d3\u540d|\u5ba2\u6237)\s*[:\uff1a]\s*([\u4e00-\u9fa5A-Za-z]{2,12})", text)
    )
    if matches:
        return matches[-1].group(1).strip()

    candidates = re.findall(r"[\u4e00-\u9fa5A-Za-z]{2,12}", text)
    blacklist = {
        "\u505c\u5361", "\u5ef6\u671f", "\u5f00\u5361", "\u7ed1\u5361", "\u529e\u5361", "\u6559\u7ec3", "\u4f1a\u7c4d",
        "\u4f1a\u5458", "\u59d3\u540d", "\u5ba2\u6237", "\u624b\u673a\u53f7", "\u7535\u8bdd", "\u5929\u6570",
    }
    for c in candidates:
        if c not in blacklist:
            return c
    return None


def detect_source(text: str) -> str | None:
    m = re.search(r"(?:\u6765\u6e90|\u6e20\u9053|\u4ecb\u7ecd\u4eba|\u63a8\u8350\u4eba)\s*[:\uff1a]\s*([^\n]+)", text)
    return m.group(1).strip() if m else None


def detect_coach(text: str, label_only: bool = False) -> str | None:
    m = re.search(r"(?:\u6559\u7ec3|\u4f1a\u7c4d|\u987e\u95ee|\u8001\u5e08|\u53d1\u9001\u8005|\u6765\u81ea)\s*[:\uff1a]\s*([A-Za-z0-9\u4e00-\u9fa5_-]+)", text)
    if m:
        return _normalize_coach(m.group(1))

    if label_only:
        return None

    for k in sorted(COACH_MAP.keys(), key=len, reverse=True):
        if k in text:
            return COACH_MAP[k]
    return None


def detect_trial_coach(text: str) -> str | None:
    """体验课专用：找"体验课情况"/"体验情况"关键词之前出现的最近一个教练名。"""
    m = TRIAL_KEYWORDS.search(text)
    if not m:
        return detect_coach(text)
    before = text[: m.start()]
    # 从关键词往前，找最近的教练名（倒序扫描 COACH_MAP）
    last_pos = -1
    last_coach = None
    for k in COACH_MAP:
        idx = before.rfind(k)
        if idx > last_pos:
            last_pos = idx
            last_coach = COACH_MAP[k]
    return last_coach


def detect_trial_date(text: str) -> str | None:
    m = re.search(r"(20\d{2}[-/]\d{1,2}[-/]\d{1,2})", text)
    if m:
        return m.group(1)
    m = re.search(r"(\d{1,2}\u6708\d{1,2}[\u65e5\u53f7])", text)
    if m:
        return m.group(1)
    return None


def should_use_ai_fallback(task: Dict[str, Any]) -> bool:
    action = task.get("action")
    if action == "create_member_and_bind_card":
        return not all([
            task.get("card_name"),
            task.get("member_name"),
            task.get("amount") not in (None, ""),
        ])
    if action in {"pause_card", "delay_card"}:
        # Avoid slow AI calls when only card_name is missing.
        if task.get("phone") and task.get("days") not in (None, "") and not task.get("card_name"):
            return False
        return not all([
            task.get("phone"),
            task.get("card_name"),
            task.get("days") not in (None, ""),
        ])
    return action is None


def merge_ai_result(rule_task: Dict[str, Any], ai_task: Dict[str, Any]) -> Dict[str, Any]:
    merged = dict(rule_task)
    field_map = {
        "name": "member_name",
        "member_name": "member_name",
        "phone": "phone",
        "card_name": "card_name",
        "days": "days",
        "amount": "amount",
        "store": "store",
        "action": "action",
    }

    for ai_key, target_key in field_map.items():
        ai_value = ai_task.get(ai_key)
        if ai_value in (None, "", []):
            continue
        if merged.get(target_key) in (None, "", []):
            merged[target_key] = ai_value

    return merged


def parse_text_to_task(text: str, self_name: str | None = None) -> Dict[str, Any]:
    clean = normalize_text(text)
    action = detect_action(clean)

    if action == "trial_record":
        coach = detect_trial_coach(clean)
    else:
        coach = detect_coach(clean, label_only=bool(self_name))

    task = {
        "action": action,
        "coach": coach,
        "member_name": detect_member_name(clean),
        "phone": detect_phone(clean),
        "card_name": detect_card_name(clean),
        "days": detect_days(clean),
        "amount": detect_amount(clean),
        "store": detect_store(clean),
        "source": detect_source(clean),
        "business_date": normalize_business_date(detect_trial_date(clean)),
        "raw_text": clean,
    }

    if action == "trial_record":
        task["trial_date"] = detect_trial_date(clean)

    if should_use_ai_fallback(task):
        try:
            ai_result = fix_task(parse_by_ai(clean), clean)
            if isinstance(ai_result, list):
                ai_result = ai_result[0] if ai_result else {}
            task = merge_ai_result(task, ai_result)
        except Exception:
            pass

    return task


def _split_text_into_blocks(text: str) -> list[str]:
    markers = list(re.finditer(r"(?:\u59d3\u540d|\u5ba2\u6237|\u4f1a\u5458)\s*[:\uff1a]\s*[\u4e00-\u9fa5A-Za-z]{2,12}", text))
    if len(markers) < 2:
        return [text]

    blocks: list[str] = []
    for i, m in enumerate(markers):
        start = m.start()
        end = markers[i + 1].start() if i + 1 < len(markers) else len(text)
        blocks.append(text[start:end].strip())
    return blocks


def _extract_upload_date(uploaded_at: str | None) -> str:
    text = str(uploaded_at or "").strip()
    if not text:
        return ""
    m = re.search(r"(20\d{2})[-/\u5e74](\d{1,2})[-/\u6708](\d{1,2})", text)
    if not m:
        return ""
    year, month, day = (int(part) for part in m.groups())
    return f"{year:04d}-{month:02d}-{day:02d}"


def parse_image_task(image_path: str, self_name: str | None = None, uploaded_at: str | None = None) -> list[Dict[str, Any]]:
    text = extract_text_from_image(image_path, self_name=self_name)
    upload_date_str = _extract_upload_date(uploaded_at)
    fallback_year = int(upload_date_str[:4]) if upload_date_str else None
    from datetime import date as _date
    upload_date_obj = _date.fromisoformat(upload_date_str) if upload_date_str else None
    image_business_date = infer_business_date(
        upload_date_str, text,
        fallback_year=fallback_year,
        upload_date=upload_date_obj,
    )

    blocks = _split_text_into_blocks(text)
    results: list[Dict[str, Any]] = []

    for block in blocks:
        task = parse_text_to_task(block, self_name=self_name)
        if image_business_date:
            task["business_date"] = image_business_date
        if uploaded_at:
            task["uploaded_at"] = str(uploaded_at).strip()
        if not task.get("coach") and self_name:
            task["coach"] = _normalize_coach(self_name)
        task["image_path"] = image_path
        results.append(task)

    return results
