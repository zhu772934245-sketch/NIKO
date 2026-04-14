from ai_parser import parse_by_ai, fix_task
from task_router import execute_task
from wechat_reader import WeChatReader
from wechat_sender import WeChatSender
from logger_util import write_log


def main():
    # manual / clipboard / wechat_window
    reader = WeChatReader(mode="wechat_window", target_name="文件传输助手")
    sender = WeChatSender(target_name="文件传输助手")

    print("本地 AI 自动化 Agent 已启动。")

    while True:
        try:
            msg = reader.loop_wait_message()

            if msg == "__EXIT__":
                print("已退出。")
                break

            # 安全前缀
            if not msg.startswith("#执行"):
                continue

            clean_msg = msg.replace("#执行", "", 1).strip()

            print("\n检测到消息：")
            print(clean_msg)
            write_log("message_detected", {"raw_message": msg, "clean_message": clean_msg})

            task = parse_by_ai(clean_msg)
            task = fix_task(task, clean_msg)

            print("\nAI 解析结果：")
            print(task)
            write_log("task_parsed", task)

            execute_task(task, headless=False)
            print("\n执行完成。")
            write_log("task_executed", task)

            result_text = f"执行完成：{task.get('action')} / {task.get('name') or task.get('phone')} / {task.get('card_name')}"
            sender.send_text(result_text)

        except KeyboardInterrupt:
            print("\n已手动终止。")
            break
        except Exception as e:
            err = str(e)
            print(f"\n运行出错：{err}")
            write_log("task_error", {"error": err})

            try:
                sender.send_text(f"执行失败：{err}")
            except Exception:
                pass


if __name__ == "__main__":
    main()