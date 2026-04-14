import re
from typing import Optional, Dict, Any
from iwod_service import IWODService  # 如果你的主脚本文件名不是 pasted_code.py，就改成实际文件名
from store_utils import DEFAULT_STORE, detect_store, normalize_store


def parse_message(text: str) -> Dict[str, Any]:
    """
    解析微信消息文本，提取动作、手机号、卡名、天数、姓名、店铺。
    支持示例：
    1. 测试一号 常规30次 延期30天
    2. 13800138000 常规30次 停卡3天
    3. 停卡
       手机号：13800138000
       卡名：常规30次
       天数：3
    4. 延期
       姓名：测试一号
       手机号：13800138000
       卡名：常规30次
       天数：30
    """

    raw = text.strip()
    normalized = raw.replace("：", ":").replace("，", " ").replace("\n", " ").strip()

    result = {
        "action": None,
        "store": DEFAULT_STORE,
        "phone": None,
        "card_name": None,
        "days": None,
        "name": None,
    }

    # 1) 动作识别
    if "停卡" in raw:
        result["action"] = "pause_card"
    elif "延期" in raw:
        result["action"] = "delay_card"
    elif "绑卡" in raw or "开卡" in raw:
        result["action"] = "create_member_and_bind_card"

    # 2) 手机号
    phone_match = re.search(r"\b1\d{10}\b", raw)
    if phone_match:
        result["phone"] = phone_match.group(0)

    # 3) 天数
    days_match = re.search(r"(\d+)\s*天", raw)
    if days_match:
        result["days"] = int(days_match.group(1))
    else:
        kv_days = re.search(r"(?:天数|延期天数|停卡天数)\s*:\s*(\d+)", normalized)
        if kv_days:
            result["days"] = int(kv_days.group(1))

    # 4) 店铺
    store_match = re.search(r"(?:店铺|场馆|门店)\s*:\s*([^\s]+.*?)(?=\s(?:姓名|手机号|卡名|天数|$))", normalized)
    if store_match:
        result["store"] = normalize_store(store_match.group(1).strip())
    else:
        result["store"] = detect_store(raw)

    # 5) 姓名
    name_match = re.search(r"(?:姓名|会员|客户)\s*:\s*([^\s]+)", normalized)
    if name_match:
        result["name"] = name_match.group(1).strip()

    # 6) 卡名
    card_match = re.search(r"(?:卡名|课程|卡名称)\s*:\s*([^\n]+)", raw.replace("：", ":"))
    if card_match:
        result["card_name"] = card_match.group(1).strip()

    # 7) 如果不是 kv 格式，尝试从自然语言里提取卡名
    if not result["card_name"]:
        action_words = ["停卡", "延期", "开卡", "绑卡"]
        cleaned = raw

        if result["phone"]:
            cleaned = cleaned.replace(result["phone"], " ")
        if result["name"]:
            cleaned = cleaned.replace(result["name"], " ")
        if result["days"] is not None:
            cleaned = re.sub(rf"{result['days']}\s*天", " ", cleaned)

        for word in action_words:
            cleaned = cleaned.replace(word, " ")

        cleaned = cleaned.replace("手机号", " ").replace("姓名", " ").replace("卡名", " ")
        cleaned = cleaned.replace("课程", " ").replace("天数", " ").replace("店铺", " ")
        cleaned = cleaned.replace("场馆", " ")

        candidate = " ".join(cleaned.split()).strip()
        if candidate:
            # 去掉过短无意义残留
            if len(candidate) >= 2:
                result["card_name"] = candidate

    return result


def validate_task(task: Dict[str, Any]) -> Optional[str]:
    action = task["action"]

    if not action:
        return "未识别到动作，只支持：停卡 / 延期 / 开卡或绑卡"

    if action in ["pause_card", "delay_card"]:
        if not task["phone"]:
            return "缺少手机号"
        if not task["card_name"]:
            return "缺少卡名"
        if not task["days"]:
            return "缺少天数"

    return None


def execute_task(service: IWODService, task: Dict[str, Any]):
    action = task["action"]

    if action == "pause_card":
        service.pause_card(
            store=task["store"],
            phone=task["phone"],
            pause_days=task["days"],
            card_name=task["card_name"],
            name=task["name"],
        )
        return

    if action == "delay_card":
        service.delay_card(
            store=task["store"],
            phone=task["phone"],
            delay_days=task["days"],
            card_name=task["card_name"],
            name=task["name"],
        )
        return

    raise Exception(f"暂不支持动作: {action}")


def main():
    service = IWODService(headless=False)

    print("微信消息执行中控已启动，输入 quit 退出。")

    while True:
        print("\n请输入微信消息内容：")
        user_input = input().strip()

        if user_input.lower() in ["quit", "exit"]:
            print("已退出。")
            break

        task = parse_message(user_input)

        print("\n解析结果：")
        print(task)

        error = validate_task(task)
        if error:
            print(f"\n解析失败：{error}")
            continue

        confirm = input("\n确认执行吗？输入 y 执行，其它键取消：").strip().lower()
        if confirm != "y":
            print("已取消。")
            continue

        try:
            execute_task(service, task)
            print("\n执行完成。")
        except Exception as e:
            print(f"\n执行失败：{e}")


if __name__ == "__main__":
    main()

