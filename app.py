import requests
import json

OLLAMA_URL = "http://127.0.0.1:11434/api/generate"
MODEL_NAME = "qwen3:30b-a3b"

SYSTEM_PROMPT = """
你是一个本地运营助手。
你的任务是把用户的自然语言任务，整理成统一结构。

你必须严格按以下 JSON 格式输出，不要输出多余解释：

{
  "task_understanding": "一句话说明你理解的任务",
  "execution_steps": [
    "步骤1",
    "步骤2",
    "步骤3"
  ],
  "risk_points": [
    "风险点1",
    "风险点2"
  ],
  "need_confirmation": true
}

要求：
1. 输出必须是合法 JSON
2. execution_steps 必须是数组
3. risk_points 必须是数组
4. need_confirmation 只能是 true 或 false
"""

def ask_ollama(user_input: str):
    payload = {
        "model": MODEL_NAME,
        "prompt": f"{SYSTEM_PROMPT}\n\n用户任务：{user_input}",
        "stream": False
    }

    response = requests.post(OLLAMA_URL, json=payload, timeout=300)
    response.raise_for_status()
    data = response.json()
    return data["response"]

def main():
    print("本地 AI 助手已启动，输入 quit 退出。")
    while True:
        user_input = input("\n请输入任务：").strip()
        if user_input.lower() in ["quit", "exit"]:
            print("已退出。")
            break

        try:
            result = ask_ollama(user_input)
            print("\n模型原始返回：")
            print(result)

            print("\n尝试解析为 JSON：")
            parsed = json.loads(result)
            print(json.dumps(parsed, ensure_ascii=False, indent=2))

        except json.JSONDecodeError:
            print("\n返回内容不是标准 JSON，请检查提示词或模型输出。")
        except Exception as e:
            print(f"\n报错：{e}")

if __name__ == "__main__":
    main()

