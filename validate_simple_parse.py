"""
简单解析策略验证脚本
策略：
  - 课程录入：姓名 + 卡种 + 金额 同时出现 → create_member_and_bind_card
  - 体验课：出现"体验课情况" → trial_record
  - 停卡：出现"停卡" → pause_card
  - 延期：出现"延期" → delay_card
"""
import re
import os
import openpyxl
from collections import defaultdict

OUTPUT_DIR = "output"

def extract_value(pattern, text, default=None):
    m = re.search(pattern, text or "")
    return m.group(1).strip() if m else default

def simple_parse(raw_text):
    """Apply the simple label-based parsing strategy."""
    text = raw_text or ""

    # --- Action detection (in order of priority) ---
    if re.search(r"停卡", text):
        action = "pause_card"
    elif re.search(r"延期", text):
        action = "delay_card"
    elif re.search(r"体验课情况|体验课记录", text):
        action = "trial_record"
    else:
        action = None

    # Core revenue fields
    name   = extract_value(r"姓名\s*[：:]\s*([^\n\d：:]{2,12})", text)
    card   = extract_value(r"卡种\s*[：:]\s*([^\n：:]+)", text)
    amount_str = extract_value(r"(?:金额|实收|金)\s*[：:]\s*([\d,，\.]+)", text)
    source = extract_value(r"来源\s*[：:]\s*([^\n]+)", text)

    # Clean amount
    amount = None
    if amount_str:
        clean = re.sub(r"[,，]", "", amount_str)
        try:
            amount = float(clean)
        except ValueError:
            pass

    # If name + card + amount all present → revenue record
    if not action and name and card and amount:
        action = "create_member_and_bind_card"

    # Detect store from text context
    if "拿铁私教" in text or "LATTE拿铁" in text:
        store = "LATTE拿铁私教健身"
    elif "运动艺术空间" in text or "LATTE 运动" in text:
        store = "LATTE 运动艺术空间"
    else:
        store = None

    return {
        "action": action,
        "name": name,
        "card": card,
        "amount": amount,
        "source": source,
        "store": store,
    }


def main():
    files = sorted([f for f in os.listdir(OUTPUT_DIR)
                    if f.startswith("daily_tasks_2026") and f.endswith(".xlsx")])

    print("=" * 80)
    print("简单解析策略验证 — 月度业绩数据")
    print("=" * 80)

    monthly_revenue = defaultdict(float)
    monthly_by_store = defaultdict(lambda: defaultdict(float))
    issues = []

    for fn in files:
        date = fn.replace("daily_tasks_", "").replace(".xlsx", "")
        wb = openpyxl.load_workbook(f"{OUTPUT_DIR}/{fn}")
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
        if len(rows) < 2:
            continue
        headers = rows[0]

        # Find raw_text column
        raw_col = None
        for i, h in enumerate(headers):
            if h and "原始" in str(h):
                raw_col = i
                break
        if raw_col is None:
            raw_col = 13  # default position

        print(f"\n── {date} ──")

        for row in rows[1:]:
            if not any(c for c in row):
                continue

            stored_member = row[3] if len(row) > 3 else None
            stored_action = row[7] if len(row) > 7 else None
            stored_amount = row[6] if len(row) > 6 else None
            stored_store  = row[9] if len(row) > 9 else None
            raw_text      = row[raw_col] if len(row) > raw_col else None

            parsed = simple_parse(raw_text)

            # Revenue tracking
            if parsed["action"] == "create_member_and_bind_card" and parsed["amount"]:
                store_key = parsed["store"] or "未知门店"
                monthly_revenue[date] += parsed["amount"]
                monthly_by_store[store_key][date] += parsed["amount"]

            # Compare stored vs parsed
            action_match = parsed["action"] == stored_action
            amount_match = (parsed["amount"] == stored_amount) or (not parsed["amount"] and not stored_amount)

            status = "OK" if action_match and amount_match else "!!"

            print(f"  {status} 存储:{stored_member}/{stored_action}/{stored_amount}/{stored_store}")
            print(f"     解析:{parsed['name']}/{parsed['action']}/{parsed['amount']}/{parsed['store']}")

            if not action_match:
                issues.append(f"{date} {stored_member}: action 不一致 存储={stored_action} 解析={parsed['action']}")
            if not amount_match:
                issues.append(f"{date} {stored_member}: amount 不一致 存储={stored_amount} 解析={parsed['amount']}")

            # Check for missing raw_text on revenue records
            if stored_action == "create_member_and_bind_card" and not raw_text:
                issues.append(f"{date} {stored_member}: 收入记录但无原始文本")

    print("\n" + "=" * 80)
    print("月度业绩汇总（简单策略提取）")
    print("=" * 80)
    total = 0
    for date in sorted(monthly_revenue.keys()):
        amt = monthly_revenue[date]
        total += amt
        print(f"  {date}: CNY {amt:,.0f}")

    print(f"\n  月度合计: CNY {total:,.0f}")

    print("\n按门店：")
    for store in sorted(monthly_by_store.keys()):
        store_total = sum(monthly_by_store[store].values())
        print(f"  {store}: CNY {store_total:,.0f}")

    print("\n" + "=" * 80)
    print(f"问题清单 ({len(issues)} 条)")
    print("=" * 80)
    for issue in issues:
        print(f"  ! {issue}")

    if not issues:
        print("  无问题")


if __name__ == "__main__":
    main()
