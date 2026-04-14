"""
run_bot.py — 微信群机器人主入口

启动两个线程并发运行：
  Thread 1：WeChatGroupMonitor — 实时监控群消息，识别业务操作后执行并回复
  Thread 2：WeChatScheduler   — 定时约课提醒（每分钟检查是否到触发时间）

使用方法：
  python run_bot.py

停止：Ctrl+C
"""

import sys
import io
import time
import threading

# 确保 Windows 终端以 UTF-8 输出，避免中文/emoji 报 UnicodeEncodeError
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
else:
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from wechat_bot_config import MONITOR_GROUPS, SCHEDULE_TASKS


def run_monitor():
    import uiautomation as auto
    with auto.UIAutomationInitializerInThread():
        from wechat_group_monitor import WeChatGroupMonitor
        monitor = WeChatGroupMonitor()
        monitor.run()


def run_scheduler():
    from wechat_scheduler import WeChatScheduler
    scheduler = WeChatScheduler()
    print("[Scheduler] 定时任务已启动")
    if SCHEDULE_TASKS:
        for t in SCHEDULE_TASKS:
            print(f"  - {t.get('time')} → {t.get('type')}")
    else:
        print("  （暂无配置定时任务）")

    while True:
        try:
            scheduler.check_and_run()
        except KeyboardInterrupt:
            raise
        except Exception as e:
            print(f"[Scheduler] 异常：{e}")
        time.sleep(60)  # 每分钟检查一次


def main():
    print("=" * 50)
    print("微信群机器人启动中")
    print(f"监控群：{MONITOR_GROUPS}")
    print("=" * 50)

    threads = []

    # ── 群消息监控线程 ──────────────────────────────
    t_monitor = threading.Thread(target=run_monitor, name="GroupMonitor", daemon=True)
    t_monitor.start()
    threads.append(t_monitor)

    # ── 定时任务线程 ────────────────────────────────
    t_sched = threading.Thread(target=run_scheduler, name="Scheduler", daemon=True)
    t_sched.start()
    threads.append(t_sched)

    print("所有线程已启动，按 Ctrl+C 停止\n")

    try:
        while True:
            # 检查线程是否意外退出
            for t in threads:
                if not t.is_alive():
                    print(f"⚠️ 线程 {t.name} 意外退出，尝试重启...")
                    if t.name == "GroupMonitor":
                        nt = threading.Thread(target=run_monitor, name="GroupMonitor", daemon=True)
                    else:
                        nt = threading.Thread(target=run_scheduler, name="Scheduler", daemon=True)
                    nt.start()
                    threads = [x for x in threads if x.name != t.name] + [nt]
            time.sleep(10)
    except KeyboardInterrupt:
        print("\n已手动停止机器人。")
        sys.exit(0)


if __name__ == "__main__":
    main()
