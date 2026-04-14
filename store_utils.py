import re

STORE_PRIVATE_GYM = "LATTE拿铁私教健身"
STORE_ART_SPACE = "LATTE 运动艺术空间"
DEFAULT_STORE = STORE_ART_SPACE

STORE_ALIASES = {
    STORE_PRIVATE_GYM: [
        "LATTE拿铁私教健身",
        "LATTE私教健身馆",
        "拿铁私教健身",
        "私教健身馆",
        "LATTE自由女神给我力量",
        "自由女神给我力量",
        "自由女神",
        "一店",
    ],
    STORE_ART_SPACE: [
        "LATTE 运动艺术空间",
        "LATTE运动艺术空间",
        "运动艺术空间",
        "LATTE不被定义战队",
        "不被定义战队",
        "不被定义",
        "二店",
    ],
}


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()


def normalize_store(store: str | None, default: str = DEFAULT_STORE) -> str:
    if not store:
        return default

    compact_store = _compact(store)
    for canonical, aliases in STORE_ALIASES.items():
        names = [canonical, *aliases]
        if any(_compact(name) in compact_store or compact_store in _compact(name) for name in names):
            return canonical

    return store.strip()


def detect_store(text: str | None, default: str = DEFAULT_STORE) -> str:
    if not text:
        return default

    normalized_text = text.replace("：", ":")
    explicit_match = re.search(r"(?:店铺|场馆|门店)\s*:\s*([^\n]+)", normalized_text, flags=re.IGNORECASE)
    if explicit_match:
        store_text = explicit_match.group(1).strip()
        store_text = re.split(r"\s+(?:姓名|会员|客户|手机号|电话|卡名|课程|天数)\s*:", store_text, maxsplit=1)[0]
        return normalize_store(store_text, default=default)

    compact_text = _compact(text)
    matches: list[tuple[int, str]] = []
    for canonical, aliases in STORE_ALIASES.items():
        for name in [canonical, *aliases]:
            compact_name = _compact(name)
            if not compact_name:
                continue
            index = compact_text.find(compact_name)
            if index >= 0:
                matches.append((index, canonical))
    if matches:
        matches.sort(key=lambda item: item[0])
        return matches[0][1]

    return default
