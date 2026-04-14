# ============================================================
# 微信群机器人配置
# 每次修改本文件后重启 run_bot.py 生效
# ============================================================

# 要实时监控的群名列表（与微信群名完全一致）
MONITOR_GROUPS = [
    "文件传输助手",  # 默认保留，方便测试
    # "LATTE员工群",
    # "LATTE运营群",
]

# 监控轮询间隔（秒）：每隔多久切换一次群读取消息
POLL_INTERVAL = 2.0

# 操作完成后是否在群内回复
REPLY_IN_GROUP = True

# 定时约课提醒任务
# time: "HH:MM" 24小时制，每天到点触发
SCHEDULE_TASKS = [
    # {"time": "09:30", "type": "booking_reminder"},
    # {"time": "16:00", "type": "booking_reminder"},
]

# 客户约课提醒数据源（JSON 文件路径）
APPOINTMENT_FILE = r"C:\ai_worker\client_appointments.json"

# 已发送提醒记录文件（防重复）
SCHEDULER_LOG_FILE = r"C:\ai_worker\logs\scheduler_sent.json"
