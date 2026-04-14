from __future__ import annotations

import os
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
SNAPSHOT_DIR = DATA_DIR / "snapshots"
INCREMENT_DIR = DATA_DIR / "increments"
RAW_EXPORT_DIR = DATA_DIR / "raw_exports"
MASTER_DIR = DATA_DIR / "master"
LOG_DIR = BASE_DIR / "logs"

for directory in [DATA_DIR, SNAPSHOT_DIR, INCREMENT_DIR, RAW_EXPORT_DIR, MASTER_DIR, LOG_DIR]:
    directory.mkdir(parents=True, exist_ok=True)

WJX_LIST_URL = os.getenv("WJX_LIST_URL", "https://www.wjx.cn/newwjx/manage/myquestionnaires.aspx")
BROWSER_DATA_DIR = Path(os.getenv("WJX_BROWSER_DATA_DIR", str(Path.cwd() / "browser_data")))
HEADLESS = os.getenv("WJX_HEADLESS", "0") == "1"
# 登录后由 wjx_login.py 生成的 storage state 文件
STORAGE_STATE_FILE = BASE_DIR / "wjx_storage_state.json"

# 只下载/统计这两个店铺的问卷
# 格式: {显示名称: 问卷名关键词}
STORE_CONFIG = {
    "LATTE私教健身馆": "私教健身",
    "LATTE运动艺术空间": "运动艺术空间",
}

TARGET_QUESTIONNAIRE_KEYWORDS = list(STORE_CONFIG.values())

# 各店铺每日资源新增表 & 汇总新课资源表
DAILY_LEADS_DIR = MASTER_DIR / "每日资源"
DAILY_LEADS_DIR.mkdir(parents=True, exist_ok=True)
NEW_COURSE_LEADS_FILE = MASTER_DIR / "新课资源表.xlsx"

SNAPSHOT_HEADERS = [
    "日期",
    "问卷名称",
    "问卷ID",
    "当前答卷总数",
    "状态",
    "页面更新时间",
    "抓取时间",
]

INCREMENT_HEADERS = [
    "日期",
    "问卷名称",
    "问卷ID",
    "昨日总数",
    "今日总数",
    "今日新增",
    "状态",
    "页面更新时间",
    "抓取时间",
]
