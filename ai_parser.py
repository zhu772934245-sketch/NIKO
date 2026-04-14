import json
import requests

OLLAMA_URL = "http://127.0.0.1:11434/api/generate"
MODEL_NAME = "qwen3:30b-a3b"

SYSTEM_PROMPT = """
你是一个健身房运营自动化助手。

用户会用非常随意的自然语言给你指令，例如：
- 测试一号 常规30次 延期30天
- 帮我把13800138000那张卡停卡3天
- 给测试一号开一张常规30次，3000块

你必须理解这些语义，并提取成 JSON。

【微信群截图布局规则】
- 左侧消息（左对齐、带昵称）= 他人发出的消息，昵称就是发送者姓名
- 右侧消息（右对齐、无昵称）= 上传者本人发出的消息，不要把右侧消息内容当作他人姓名
- 如果文本末尾有 [系统注释] 说明右侧消息归属，以该注释为准

【一图多数据规则】
- 如果图中有多个独立业务记录（多个姓名/多笔金额/多个不同客户），每条独立返回一个 JSON 对象
- 多条时返回 JSON 数组 []，单条时返回单个 {}

输出格式（必须严格）：
{
  “action”: “pause_card 或 delay_card 或 create_member_and_bind_card”,
  “store”: “LATTE 运动艺术空间”,
  “phone”: “手机号，没有就返回 null”,
  “name”: “姓名，没有就返回 null”,
  “card_name”: “卡名称，没有就返回 null”,
  “days”: 整数，没有就返回 null,
  “amount”: 数字，没有就返回 null
}

理解规则：
1. 出现”停卡” → action = pause_card
2. 出现”延期” → action = delay_card
3. 出现”开卡 / 办卡 / 绑卡” → action = create_member_and_bind_card
4. “30天 / 停卡3天 / 延期30天” → days = 数字
5. “常规30次 / 私教卡 / 30次卡” → card_name
6. 11位数字 → phone
7. 中文人名（例如：测试一号） → name
8. 默认：
store = “LATTE 运动艺术空间”
9. 必须尽可能提取信息，不要返回 null，除非真的没有

严格要求：
- 只返回 JSON 或 JSON 数组
- 不要解释
- 不要 markdown
- 不要多余内容
"""

def ask_ai(text: str) -> str:
    payload = {
        "model": MODEL_NAME,
        "prompt": SYSTEM_PROMPT + "\n用户输入：" + text,
        "stream": False
    }
    response = requests.post(OLLAMA_URL, json=payload, timeout=300)
    response.raise_for_status()
    data = response.json()
    return data["response"]

def parse_by_ai(text: str) -> dict | list:
    raw = ask_ai(text).strip()

    if raw.startswith("```"):
        raw = raw.strip("`")
        raw = raw.replace("json", "", 1).strip()

    try:
        result = json.loads(raw)
    except Exception as e:
        raise Exception(f"AI 返回不是合法 JSON：{raw}\n原始错误：{e}")

    return result  # 可能是 dict（单条）或 list（多条）

def fix_task(task: dict, original_text: str = "") -> dict:
    if not task.get("action"):
        if "停卡" in original_text:
            task["action"] = "pause_card"
        elif "延期" in original_text:
            task["action"] = "delay_card"
        elif "开卡" in original_text or "绑卡" in original_text or "办卡" in original_text:
            task["action"] = "create_member_and_bind_card"

    if not task.get("store"):
        task["store"] = "LATTE 运动艺术空间"

    return task
