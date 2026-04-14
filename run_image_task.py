"""
启动脚本：强制 UTF-8，禁用 Paddle JIT 编译，把 stdout/stderr 写入日志文件
"""
import sys
import os
from pathlib import Path

# 禁用 Paddle C++ JIT 编译（防止后台运行时卡死）
os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
os.environ["FLAGS_use_mkldnn"] = "0"
os.environ["FLAGS_enable_pir_api"] = "0"
os.environ["FLAGS_call_stack_level"] = "0"
os.environ["PYTHONIOENCODING"] = "utf-8"

LOG_FILE = Path(__file__).parent / "logs" / "image_task_runner.log"
LOG_FILE.parent.mkdir(exist_ok=True)


class TeeWriter:
    def __init__(self, file_path):
        self._file = open(file_path, "a", encoding="utf-8", errors="replace", buffering=1)

    def write(self, s):
        self._file.write(s)
        self._file.flush()

    def flush(self):
        self._file.flush()

    def isatty(self):
        return False


tee = TeeWriter(LOG_FILE)
sys.stdout = tee
sys.stderr = tee

print(f"[run_image_task] 启动，日志: {LOG_FILE}", flush=True)

import runpy
runpy.run_path(str(Path(__file__).parent / "image_task_runner.py"), run_name="__main__")
