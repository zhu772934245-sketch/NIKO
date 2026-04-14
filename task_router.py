from iwod_service import IWODService
from store_utils import DEFAULT_STORE, normalize_store


def validate_task(task: dict) -> None:
    action = task.get("action")

    if action not in ["pause_card", "delay_card", "create_member_and_bind_card"]:
        raise Exception(f"不支持的动作：{action}")

    if not task.get("store"):
        task["store"] = DEFAULT_STORE
    else:
        task["store"] = normalize_store(task["store"])

    if action in ["pause_card", "delay_card"]:
        if not task.get("phone"):
            raise Exception("缺少手机号")
        if not task.get("card_name"):
            raise Exception("缺少卡名称")
        if not task.get("days"):
            raise Exception("缺少天数")

    if action == "create_member_and_bind_card":
        required = ["phone", "name", "card_name", "amount"]
        for field in required:
            if task.get(field) in [None, ""]:
                raise Exception(f"开卡/绑卡缺少字段：{field}")


def execute_task(task: dict, headless: bool = False):
    validate_task(task)

    service = IWODService(headless=headless)
    action = task["action"]

    if action == "pause_card":
        return service.pause_card(
            store=task["store"],
            phone=task["phone"],
            pause_days=int(task["days"]),
            card_name=task["card_name"],
            name=task.get("name"),
        )

    if action == "delay_card":
        return service.delay_card(
            store=task["store"],
            phone=task["phone"],
            delay_days=int(task["days"]),
            card_name=task["card_name"],
            name=task.get("name"),
        )

    if action == "create_member_and_bind_card":
        return service.create_member_and_bind_card(
            store=task["store"],
            name=task["name"],
            phone=task["phone"],
            card_type=task["card_name"],
            amount=task["amount"],
        )

    raise Exception(f"未处理动作：{action}")
