"""
Apply manual corrections to deduped data and overwrite Excel files.
Corrections:
1. Peng Che -> Peng Ao (OCR error)
2. Duan Zhu Yi -> Duan Jia Yi (OCR error)
3. Delete Liu Juan 16258 (payment screenshot from non-LATTE group)
4. Merge Zhang Lu Yao / Zhang Lu Yao -> keep one record
"""
import json
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from openpyxl import Workbook

ROOT = Path(__file__).parent
DEDUPED = ROOT / "reparse_deduped.json"
OUTPUT_DIR = ROOT / "output"
OUTPUT_DIR.mkdir(exist_ok=True)

HEADERS = ["日期", "业务日期", "教练", "会员", "手机号", "卡名",
           "金额", "动作", "优先级", "店铺", "来源", "问卷匹配",
           "图片路径", "原始文字"]


def fix_yesterday_date(biz_date: str, timestamp: str, upload_date: str) -> str:
    """Resolve '昨天'/'前天' timestamps to correct business date."""
    ts = timestamp or ""
    if "昨天" in ts:
        try:
            return (date.fromisoformat(upload_date[:10]) - timedelta(days=1)).isoformat()
        except Exception:
            pass
    if "前天" in ts:
        try:
            return (date.fromisoformat(upload_date[:10]) - timedelta(days=2)).isoformat()
        except Exception:
            pass
    return biz_date


# 教练别名 → 标准名
COACH_ALIAS = {
    "米姐": "小米", "小米": "小米", "Cindy": "小米",
    "刘燕": "大雁", "大雁": "大雁",
    "琳达": "琳达", "Linda": "琳达",
    "盟盟": "盟盟", "阿盟": "盟盟",
    "刘娟": "刘娟", "刘姐": "刘娟",
    "洁洁": "洁洁",
    "前前": "前前", "LATTE 前前": "前前",
    "木木": "木木", "雯雯": "雯雯",
    "AMber": "AMber", "Amber": "AMber", "鱼": "AMber",
    "Cacey": "Cacey", "Niko": "Niko",
}

# 来源规范化
SOURCE_MAP = {
    "续卡": "续卡", "续课": "续课",
    "抖音": "抖音",
    "到访": "到访", "来访": "到访",
    "美团": "美团",
    "转介绍": "转介绍",
}

def normalize_coach(raw: str) -> str:
    raw = (raw or "").strip()
    return COACH_ALIAS.get(raw, raw)

def normalize_source(raw: str) -> str:
    raw = (raw or "").strip()
    for k, v in SOURCE_MAP.items():
        if k in raw:
            return v
    return raw


def load_records():
    records = json.loads(DEDUPED.read_text(encoding="utf-8"))
    corrected = []
    trial_zhang_seen = False

    for r in records:
        name = r.get("name", "") or ""
        amount = r.get("amount")
        group = r.get("group_name", "") or ""

        # Correction 1: OCR fix
        if name == "\u5f6d\u64a4":  # 彭撤
            r["name"] = "\u5f6d\u50b2"  # 彭傲
            sys.stderr.write("  [fix] Peng Che -> Peng Ao\n")

        # Correction 2: OCR fix
        if name == "\u6bb5\u4f4f\u4e00":  # 段住一
            r["name"] = "\u6bb5\u4f73\u4e00"  # 段佳一
            sys.stderr.write("  [fix] Duan Zhu Yi -> Duan Jia Yi\n")

        # Correction 3: Delete payment screenshot misread
        if name == "\u5218\u5a1f" and amount == 16258 and "\u6728\u5b50\u674e" in group:
            sys.stderr.write("  [drop] Liu Juan 16258 (non-LATTE group)\n")
            continue

        # Correction 4: Apr02 ¥5880 no name → not a sales record, delete
        if not name and amount == 5880 and r.get("biz_date", "").startswith("2026-04-02"):
            sys.stderr.write("  [drop] Apr02 5880 no name (not a sales record)\n")
            continue

        # Correction 5: Apr06 Li Shi amount = 268
        if name == "\u674e\u5e08" and r.get("biz_date", "").startswith("2026-04-06"):
            r["amount"] = 268
            sys.stderr.write("  [fix] Li Shi amount -> 268\n")

        # Correction 6: Apr13 income record does not exist, delete
        if r.get("action") == "create_member_and_bind_card" and r.get("biz_date", "").startswith("2026-04-13"):
            sys.stderr.write("  [drop] Apr13 income record does not exist\n")
            continue

        # Correction 7: Deng Min Apr10 25580 - add coach split (洁7:3公司, OCR missed brackets)
        if name == "\u9093\u654f" and r.get("biz_date", "").startswith("2026-04-10") and r.get("amount") == 25580:
            r["raw_text_override"] = "金额：25580（洁7:3公司）"
            sys.stderr.write("  [fix] Deng Min Apr10 25580 -> add coach split 洁7:3公司\n")

        # Correction 8: Peng Ao Apr01 2880 - three-way split 雯雯/小米/Niko 2.5/5/2.5
        if r.get("task_id") == "1775936655722418":
            r["raw_text_override"] = "金额：2880（雯雯/小米/Niko 2.5/5/2.5）"
            sys.stderr.write("  [fix] Peng Ao Apr01 2880 -> add coach split 雯雯/小米/Niko 2.5/5/2.5\n")

        # Correction 9: Merge duplicate trial records (same person, OCR variant)
        # Zhang Lu Yao (task 1775741497094) and Zhang Lu Yao (task 1775744301076)
        if r.get("action") == "trial_record" and name in ("\u5f20\u8def\u9065", "\u5f20\u8def\u7476"):
            if trial_zhang_seen:
                sys.stderr.write("  [merge] duplicate Zhang Lu Yao trial, skipping\n")
                continue
            trial_zhang_seen = True
            r["name"] = "\u5f20\u8def\u7476"  # 张路瑶
            r["coach"] = "\u5218\u5a1f"  # 刘娟

        # Fix "昨天"/"前天" timestamps → correct business date
        r["biz_date"] = fix_yesterday_date(
            r.get("biz_date", ""),
            r.get("timestamp", ""),
            r.get("upload_date", ""),
        )

        corrected.append(r)

    return corrected


def make_row(rec: dict) -> dict:
    biz_date = rec.get("biz_date") or rec.get("upload_date", "")[:10]
    upload_date = rec.get("upload_date", "")[:10]
    card = rec.get("card") or ""
    if card == "李卡":
        card = "季卡"
    return {
        "日期":    upload_date,
        "业务日期": biz_date,
        "教练":    normalize_coach(rec.get("coach") or ""),
        "会员":    rec.get("name") or "",
        "手机号":  rec.get("phone") or "",
        "卡名":    card,
        "金额":    rec.get("amount") or "",
        "动作":    rec.get("action") or "",
        "优先级":  None,
        "店铺":    rec.get("store") or "",
        "来源":    normalize_source(rec.get("source") or ""),
        "问卷匹配": "",
        "图片路径": "",
        "原始文字": rec.get("raw_text_override") or json.dumps(rec, ensure_ascii=False),
    }


def main():
    sys.stderr.write("Applying corrections...\n")
    records = load_records()
    sys.stderr.write(f"  {len(records)} records after correction\n\n")

    by_date = defaultdict(list)
    for rec in records:
        biz_date = rec.get("biz_date") or rec.get("upload_date", "")[:10]
        by_date[biz_date].append(rec)

    revenue_total = 0
    total_written = 0

    for biz_date in sorted(by_date.keys()):
        path = OUTPUT_DIR / f"daily_tasks_{biz_date}.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.append(HEADERS)

        print(f"\n=== {biz_date} ===")
        for rec in by_date[biz_date]:
            row = make_row(rec)
            ws.append([row.get(h, "") for h in HEADERS])
            total_written += 1

            action = rec.get("action", "")
            name = rec.get("name") or "?"
            amount = rec.get("amount")
            coach = rec.get("coach") or "-"
            store = rec.get("store") or "-"
            tag = {
                "create_member_and_bind_card": "[income]",
                "trial_record": "[trial]",
                "pause_card":   "[pause]",
                "delay_card":   "[delay]",
            }.get(action, "[other]")
            amt_str = f" CNY{amount:,.0f}" if amount else ""
            print(f"  {tag} {name}{amt_str} coach={coach} store={store}")
            if action == "create_member_and_bind_card" and amount:
                revenue_total += amount

        wb.save(path)
        print(f"  -> {path.name}")

    print(f"\n{'='*50}")
    print(f"total records: {total_written}")
    print(f"revenue total: CNY {revenue_total:,.0f}")


if __name__ == "__main__":
    main()
