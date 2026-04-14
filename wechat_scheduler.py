"""
wechat_scheduler.py

定时向客户发送约课提醒消息。

数据源：client_appointments.json（路径在 wechat_bot_config.py 配置）
已发送记录：logs/scheduler_sent.json（防止当天重复发送）

每分钟由主循环调用 check_and_run()，到达配置时间点则触发发送。
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, date
from typing import Optional

from wechat_bot_config import SCHEDULE_TASKS, APPOINTMENT_FILE, SCHEDULER_LOG_FILE
from wechat_group_sender import WeChatGroupSender


# ── 数据加载 ──────────────────────────────────────────────────────────────

def _load_appointments() -> list[dict]:
    if not os.path.exists(APPOINTMENT_FILE):
        return []
    try:
        with open(APPOINTMENT_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"[Scheduler] 读取约课数据失败: {e}")
        return []


def _load_sent_log() -> dict:
    if not os.path.exists(SCHEDULER_LOG_FILE):
        return {}
    try:
        with open(SCHEDULER_LOG_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save_sent_log(log: dict):
    os.makedirs(os.path.dirname(SCHEDULER_LOG_FILE), exist_ok=True)
    with open(SCHEDULER_LOG_FILE, "w", encoding="utf-8") as f:
        json.dump(log, f, ensure_ascii=False, indent=2)


# ── 发送逻辑 ──────────────────────────────────────────────────────────────

def _build_message(appointment: dict, today: date) -> str:
    """根据模板生成约课提醒消息。"""
    tpl = appointment.get(
        "message_template",
        "Hi {name}，{coach} 教练提醒您记得预约本周课程，期待和您一起训练 💪",
    )
    weekday_cn = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
    day_str = weekday_cn[today.weekday()]
    return tpl.format(
        name=appointment.get("name", "同学"),
        coach=appointment.get("coach", "教练"),
        day=day_str,
    )


def _should_remind_today(appointment: dict, today: date) -> bool:
    """判断该客户今天是否需要提醒。
    reminder_days: 每周第几天（1=周一，7=周日）列表，空则每天提醒。
    """
    reminder_days = appointment.get("reminder_days")
    if not reminder_days:
        return True  # 未配置则每天提醒
    # date.isoweekday(): 1=Monday … 7=Sunday
    return today.isoweekday() in reminder_days


def run_booking_reminders(sender: WeChatGroupSender):
    """遍历约课列表，向今天需要提醒的客户发送消息。"""
    today = date.today()
    today_str = today.isoformat()
    sent_log = _load_sent_log()

    appointments = _load_appointments()
    if not appointments:
        print("[Scheduler] 约课列表为空，跳过")
        return

    sent_count = 0
    for appt in appointments:
        name = appt.get("name", "")
        target = appt.get("target_group") or appt.get("wechat_name", "")
        if not target:
            print(f"[Scheduler] 跳过 {name}：未配置 target_group 或 wechat_name")
            continue

        # 今天是否需要提醒
        if not _should_remind_today(appt, today):
            continue

        # 今天是否已经发过
        sent_key = f"{today_str}|{name}|{target}"
        if sent_log.get(sent_key):
            continue

        msg = _build_message(appt, today)
        print(f"[Scheduler] 发送约课提醒 → {target} ({name})")
        try:
            ok = sender.send_to_group(msg, target)
            if ok:
                sent_log[sent_key] = datetime.now().strftime("%H:%M")
                sent_count += 1
        except Exception as e:
            print(f"[Scheduler] 发送失败：{e}")

    if sent_count:
        _save_sent_log(sent_log)
        print(f"[Scheduler] 本次共发送 {sent_count} 条约课提醒")


# ── 定时检查（每分钟被 run_bot.py 调用）──────────────────────────────────

class WeChatScheduler:
    def __init__(self):
        self.sender = WeChatGroupSender()
        self._triggered_today: dict[str, str] = {}  # "HH:MM" -> date_str

    def check_and_run(self):
        """检查是否到达触发时间，到则执行对应任务。"""
        if not SCHEDULE_TASKS:
            return

        now = datetime.now()
        current_time = now.strftime("%H:%M")
        today_str = now.strftime("%Y-%m-%d")

        for task_cfg in SCHEDULE_TASKS:
            trigger_time = task_cfg.get("time", "")
            task_type = task_cfg.get("type", "")

            if current_time != trigger_time:
                continue

            key = f"{trigger_time}|{task_type}"
            # 同一天同一时间点只触发一次
            if self._triggered_today.get(key) == today_str:
                continue

            self._triggered_today[key] = today_str
            print(f"[Scheduler] 触发定时任务 {trigger_time} type={task_type}")

            if task_type == "booking_reminder":
                try:
                    run_booking_reminders(self.sender)
                except Exception as e:
                    print(f"[Scheduler] 约课提醒执行失败: {e}")
            else:
                print(f"[Scheduler] 未知任务类型：{task_type}")
