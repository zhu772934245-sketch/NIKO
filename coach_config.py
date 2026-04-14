"""
统一教练名称映射配置
所有模块（image_parser、course_hours_fetch、dianping）统一从此处导入
"""
from __future__ import annotations

# 教练名映射：图片/约课系统中出现的叫法 → 数据处理标准名称
COACH_MAP: dict[str, str] = {
    # 小米
    "米姐": "小米", "小米": "小米", "小米Cindy": "小米", "Cindy": "小米",
    # 洁洁
    "洁洁": "洁洁",
    # 大雁
    "刘燕": "大雁", "大雁": "大雁",
    # 琳达
    "琳达": "琳达", "Linda": "琳达",
    # 盟盟
    "盟盟": "盟盟", "阿盟": "盟盟", "盟": "盟盟",
    # 刘娟
    "刘娟": "刘娟",
    # AMber
    "鱼": "AMber", "Amber": "AMber", "AMber": "AMber", "amber": "AMber",
    # 木木
    "木木": "木木",
    # 雯雯
    "雯雯": "雯雯",
    # 前前
    "前前": "前前", "前": "前前",
    # 其他
    "Cacey": "Cacey", "Niko": "Niko",
    # 公司
    "公司": "公司",
}

# 标准名称集合（用于反查）
COACH_STANDARD_NAMES: set[str] = set(COACH_MAP.values())

# 门店月度业绩目标（元）
MONTHLY_REVENUE_TARGETS: dict[str, float] = {
    "LATTE拿铁私教健身": 150000.0,
    "LATTE 运动艺术空间": 120000.0,
}

# 门店月度课时目标
MONTHLY_HOURS_TARGETS: dict[str, int] = {
    "LATTE拿铁私教健身": 200,
    "LATTE 运动艺术空间": 160,
}

# 门店名称标准化映射
STORE_NAME_MAP: dict[str, str] = {
    "LATTE私教健身馆": "LATTE拿铁私教健身",
    "LATTE拿铁私教健身": "LATTE拿铁私教健身",
    "LATTE拿铁私教健身馆": "LATTE拿铁私教健身",
    "LATTE私教健身": "LATTE拿铁私教健身",
    "LATTE运动艺术空间": "LATTE 运动艺术空间",
    "LATTE拿铁运动艺术空间": "LATTE 运动艺术空间",
    "LATTE 运动艺术空间": "LATTE 运动艺术空间",
}

STORES = list(MONTHLY_REVENUE_TARGETS.keys())


def normalize_coach(raw: str) -> str:
    """标准化教练名：精确匹配 > 去门店后缀 > 关键词匹配。"""
    name = (raw or "").strip()
    if not name:
        return "未分配"
    # 去掉 "教练名-门店名" 格式
    if "-" in name:
        name = name.split("-")[0].strip()
    # 精确匹配
    if name in COACH_MAP:
        return COACH_MAP[name]
    # 关键词匹配（长词优先）
    for k in sorted(COACH_MAP.keys(), key=len, reverse=True):
        if k in name:
            return COACH_MAP[k]
    return name


def normalize_store(raw: str | None, default: str = "LATTE拿铁私教健身") -> str:
    text = (raw or "").strip()
    if text in STORE_NAME_MAP:
        return STORE_NAME_MAP[text]
    for key, target in STORE_NAME_MAP.items():
        if key in text:
            return target
    return text or default


def completion_rate(actual: float, target: float) -> str:
    if target <= 0:
        return "N/A"
    rate = actual / target * 100
    return f"{rate:.0f}%"
