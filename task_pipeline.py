from __future__ import annotations

from iwod_service import IWODService
from store_utils import DEFAULT_STORE, detect_store, normalize_store
from dedupe_registry import find_processed_task, mark_task_processed
from wjx_matcher import match_summary


def normalize_task(task: dict) -> dict:
    normalized = dict(task)
    normalized["store"] = normalize_store(normalized.get("store"), default=DEFAULT_STORE)

    for key in ["phone", "card_name", "member_name", "name"]:
        value = normalized.get(key)
        if isinstance(value, str):
            normalized[key] = value.strip()

    amount = normalized.get("amount")
    if isinstance(amount, str):
        amount = amount.strip()
        if amount:
            normalized["amount"] = float(amount)

    days = normalized.get("days")
    if isinstance(days, str):
        days = days.strip()
        if days:
            normalized["days"] = int(float(days))

    if normalized.get("member_name") and not normalized.get("name"):
        normalized["name"] = normalized["member_name"]

    return normalized


def merge_store_from_sender(task: dict, sender: str | None) -> dict:
    normalized = normalize_task(task)
    sender_store = detect_store(sender, default=DEFAULT_STORE)
    parsed_store = normalize_store(normalized.get("store"), default=DEFAULT_STORE)

    if parsed_store == DEFAULT_STORE and sender_store != DEFAULT_STORE:
        normalized["store"] = sender_store
    else:
        normalized["store"] = parsed_store

    return normalized


def _raise_missing(missing: list[str]):
    msg = f"任务缺少必要字段: {', '.join(missing)}"
    if "card_name" in missing or "days" in missing:
        msg += "；请补充示例：卡名=常规30次，天数=5（也支持“一个月/一周/卡5”）"
    raise Exception(msg)


def validate_task_fields(task: dict):
    action = task.get("action")

    if action not in ["pause_card", "delay_card", "create_member_and_bind_card", "trial_record"]:
        raise Exception(f"不支持的动作: {action}")

    if action == "trial_record":
        return

    if action in ["delay_card", "pause_card"]:
        required = ["phone", "card_name", "days"]
        missing = [field for field in required if task.get(field) in [None, ""]]
        if missing:
            _raise_missing(missing)
        return

    missing = [f for f in ["card_name", "member_name", "amount"] if task.get(f) in [None, ""]]
    if missing:
        _raise_missing(missing)

    source = str(task.get("source") or "").lower()
    is_renewal = any(kw in source for kw in ["续费", "续课", "续卡"])

    if not task.get("phone") and not task.get("member_name"):
        raise Exception("任务缺少必要字段: 电话和姓名至少需要一个")

    if not task.get("phone") and not is_renewal:
        print("  [提示] 新客无手机号，将按姓名尝试检索老会员，未找到则跳过录入")


def execute_task(task: dict, headless: bool = False):
    normalized = normalize_task(task)
    validate_task_fields(normalized)

    processed = find_processed_task(normalized)
    if processed:
        return f"Duplicate task skipped ({processed.get('processed_at', '')})"

    if normalized.get("action") == "trial_record":
        from image_task_runner import append_trial_to_leads

        wjx = match_summary(normalized.get("phone"), normalized.get("member_name"))
        normalized["wjx_match"] = wjx
        print(f"  [问卷比对] {wjx}")
        result = append_trial_to_leads(normalized)
        result = f"{result}\n  问卷比对: {wjx}"
        mark_task_processed(normalized, result)
        return result

    service = IWODService(headless=headless)
    action = normalized["action"]

    if action == "delay_card":
        service.delay_card(
            store=normalized["store"],
            phone=normalized["phone"],
            delay_days=normalized["days"],
            card_name=normalized["card_name"],
            name=normalized.get("member_name"),
        )
        result = "延期执行完成"
        mark_task_processed(normalized, result)
        return result

    if action == "pause_card":
        service.pause_card(
            store=normalized["store"],
            phone=normalized["phone"],
            pause_days=normalized["days"],
            card_name=normalized["card_name"],
            name=normalized.get("member_name"),
        )
        result = "停卡执行完成"
        mark_task_processed(normalized, result)
        return result

    wjx = match_summary(normalized.get("phone"), normalized.get("member_name"))
    normalized["wjx_match"] = wjx
    print(f"  [问卷比对] {wjx}")
    service.create_member_and_bind_card(
        store=normalized["store"],
        name=normalized["member_name"],
        phone=normalized["phone"],
        card_type=normalized["card_name"],
        amount=normalized["amount"],
    )

    verify_result = {"success": False, "message": "验证未执行"}
    try:
        verify_service = IWODService(headless=service.headless)
        verify_result = verify_service.verify_card_enrollment(
            store=normalized["store"],
            phone=normalized.get("phone", ""),
            name=normalized.get("member_name", ""),
            card_name=normalized["card_name"],
        )
    except Exception as ve:
        verify_result = {"success": False, "message": f"验证异常: {ve}"}

    verify_msg = verify_result.get("message", "")
    result = f"开卡/绑卡执行完成\n  问卷比对: {wjx}\n  录入验证: {verify_msg}"
    mark_task_processed(normalized, result)
    return result
