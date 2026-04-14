# -*- coding: utf-8 -*-
"""重建缺失的 daily_tasks xlsx 文件，从备份 monthly_coach_revenue.details 提取数据"""
import json
import openpyxl
from collections import defaultdict
from pathlib import Path

BACKUP = Path("c:/ai_worker/backups/online_site/20260413_091057/local/cloud/data/staff-revenue.json")
OUTPUT_DIR = Path("c:/ai_worker/output")

import sys
sys.path.insert(0, str(Path(__file__).parent))
from coach_config import STORES, normalize_store
# STORES = ['LATTE拿铁私教健身', 'LATTE 运动艺术空间'] (from MONTHLY_REVENUE_TARGETS keys)
STORE_LATTE = STORES[0]   # 拿铁（无空格）
STORE_SPORT = STORES[1]   # 运动艺术空间（有空格）

# 使用与 daily_tasks_2026-04-11.xlsx 一致的列名（日期/店铺 不是 业务日期/门店）
HEADERS = [
    "日期", "教练", "会员", "手机号", "卡名",
    "金额", "动作", "天数", "店铺", "来源",
    "图片路径", "原始文字",
]

d = json.load(open(BACKUP, encoding="utf-8"))
details = d.get("monthly_coach_revenue", {}).get("details", [])

EXISTING = {"2026-04-11", "2026-04-13"}
by_date = defaultdict(list)

for r in details:
    dt = r.get("date", "")
    if not dt or dt in EXISTING:
        continue
    # 用 LATTE 后是否有空格区分两家店
    raw_store = r.get("store_name", "")
    has_space = len(raw_store) > 5 and raw_store[5] == " "
    correct_store = STORE_SPORT if has_space else STORE_LATTE
    by_date[dt].append({**r, "store_name": correct_store})

for dt, recs in sorted(by_date.items()):
    out_path = OUTPUT_DIR / f"daily_tasks_{dt}.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(HEADERS)
    for r in recs:
        ws.append([
            dt,                               # 日期
            r.get("coach", ""),               # 教练
            r.get("member_name", ""),         # 会员
            r.get("phone", ""),               # 手机号
            r.get("card_name", ""),           # 卡名
            r.get("amount", 0),               # 金额
            "create_member_and_bind_card",    # 动作
            "",                               # 天数
            r.get("store_name", ""),          # 店铺
            r.get("source", ""),              # 来源
            "",                               # 图片路径
            f"{r.get('member_name','')} {r.get('card_name','')} {r.get('amount',0)}",  # 原始文字
        ])
    wb.save(out_path)
    print(f"created: {out_path.name}")
    for r in recs:
        print(f"  {r['coach']}  {r['store_name']}  {r['amount']}")

print("\n写入完成")
