"""
LATTE 每日工作流一键脚本
用法：
  python daily_workflow.py            # 跑今天
  python daily_workflow.py 2026-04-10 # 跑指定日期（补跑昨天等）

步骤：
  Step 1  问卷星数据抓取
  Step 2  服务器图片任务处理（OCR 识别 + IWOD 录入）
  Step 3  IWOD 课时抓取
  Step 4  汇总构建 JSON + 上传服务器
"""
import sys
import os
import hashlib
import json
import shutil
import subprocess
import time
from datetime import date, datetime
from pathlib import Path
from shutil import which

# ── 编码修复（Windows GBK 终端）──
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

PROJECT_ROOT = Path(__file__).resolve().parent

# ── Mac mini 暂存区配置 ──
MAC_MINI_SERVER = "admin@lattehncs.xyz"
MAC_MINI_SYNC_BASE = "latte_sync"


def pull_from_staging(remote_subpath: str, local_dir: Path, label: str) -> bool:
    """从服务器暂存区拉取数据到本地目录，返回是否成功。"""
    local_dir.mkdir(parents=True, exist_ok=True)
    remote = f"{MAC_MINI_SERVER}:~/{MAC_MINI_SYNC_BASE}/{remote_subpath}/."
    result = subprocess.run(
        ["scp", "-r", "-o", "StrictHostKeyChecking=no", remote, str(local_dir)],
        cwd=PROJECT_ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    if result.returncode == 0:
        log(f"  [拉取完成] {label}")
        return True
    else:
        log(f"  [拉取失败] {label} (exit {result.returncode})")
        for line in result.stdout.splitlines():
            log(f"    {line}")
        return False


# ── 目标日期 ──
if len(sys.argv) > 1:
    target_date = date.fromisoformat(sys.argv[1])
else:
    target_date = date.today()

TARGET = target_date.isoformat()
RUN_ID = datetime.now().strftime("%Y%m%d_%H%M%S")
LOG_DIR = PROJECT_ROOT / "logs" / "workflow"
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG_FILE = LOG_DIR / f"daily_workflow_{TARGET}_{RUN_ID}.log"
STATUS_FILE = PROJECT_ROOT / "cloud" / "data" / "workflow-status.json"
LATEST_LOG_FILE = PROJECT_ROOT / "cloud" / "data" / "workflow-latest.log"
REMOTE_MONITOR_DIR = "admin@lattehncs.xyz:/var/www/company-site/data/"
SCP_EXE = Path(which("scp") or r"C:\Windows\System32\OpenSSH\scp.exe")
MONITOR_SYNC_INTERVAL_SECONDS = 15
LAST_MONITOR_SYNC = 0.0

STATUS = {
    "run_id": RUN_ID,
    "target_date": TARGET,
    "status": "running",
    "started_at": datetime.now().isoformat(timespec="seconds"),
    "updated_at": datetime.now().isoformat(timespec="seconds"),
    "finished_at": None,
    "current_step": None,
    "log_file": str(LOG_FILE),
    "steps": [],
}


def write_status():
    STATUS["updated_at"] = datetime.now().isoformat(timespec="seconds")
    STATUS_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATUS_FILE.write_text(
        json.dumps(STATUS, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    sync_monitor_files(force=True)


def sync_monitor_files(force=False):
    global LAST_MONITOR_SYNC
    now = time.time()
    if not force and now - LAST_MONITOR_SYNC < MONITOR_SYNC_INTERVAL_SECONDS:
        return
    LAST_MONITOR_SYNC = now

    try:
        if LOG_FILE.exists():
            shutil.copyfile(LOG_FILE, LATEST_LOG_FILE)
        files = [str(STATUS_FILE)]
        if LATEST_LOG_FILE.exists():
            files.append(str(LATEST_LOG_FILE))
        subprocess.run(
            [str(SCP_EXE), *files, REMOTE_MONITOR_DIR],
            cwd=PROJECT_ROOT,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=25,
            check=False,
        )
    except Exception:
        # Monitoring upload must never stop the business workflow.
        pass


def log(message=""):
    line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {message}"
    print(line, flush=True)
    with LOG_FILE.open("a", encoding="utf-8") as fp:
        fp.write(line + "\n")
    sync_monitor_files()


def start_step(title):
    step_info = {
        "name": title,
        "status": "running",
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "finished_at": None,
        "return_code": None,
        "message": "",
    }
    STATUS["current_step"] = title
    STATUS["steps"].append(step_info)
    write_status()
    log("")
    log("─" * 50)
    log(f"  {title}")
    log("─" * 50)
    return step_info


def finish_step(step_info, status="success", message="", return_code=None):
    step_info["status"] = status
    step_info["finished_at"] = datetime.now().isoformat(timespec="seconds")
    step_info["return_code"] = return_code
    step_info["message"] = message
    STATUS["current_step"] = None
    write_status()
    log(f"  [{status}] {message}")


write_status()
log(f"\n{'='*50}")
log(f"  LATTE 每日工作流  目标日期: {TARGET}")
log(f"  运行ID: {RUN_ID}")
log(f"  日志文件: {LOG_FILE}")
log(f"  状态文件: {STATUS_FILE}")
log(f"{'='*50}\n")


def step(title):
    return start_step(title)


def run(cmd, cwd=None):
    log(f"  $ {cmd}")
    started = datetime.now()
    process = subprocess.Popen(
        cmd, shell=True, cwd=cwd or PROJECT_ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    assert process.stdout is not None
    for raw_line in process.stdout:
        log(f"    {raw_line.rstrip()}")
    return_code = process.wait()
    elapsed = (datetime.now() - started).total_seconds()
    log(f"  [exit {return_code}] {cmd} ({elapsed:.1f}s)")
    return return_code == 0


def deploy_command() -> str:
    if os.name == "nt":
        return f'cmd /c "{PROJECT_ROOT / "deploy_to_server.bat"}"'
    return f'bash "{PROJECT_ROOT / "deploy_to_server.sh"}"'


def _hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _stable_xlsx_hash(path: Path) -> str:
    try:
        from openpyxl import load_workbook

        workbook = load_workbook(path, data_only=True, read_only=True)
        rows = []
        for sheet in workbook.worksheets:
            rows.append(["__sheet__", sheet.title])
            for row in sheet.iter_rows(values_only=True):
                rows.append([
                    "" if value is None else str(value)
                    for value in row
                ])
        payload = json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
        return _hash_bytes(payload.encode("utf-8"))
    except Exception:
        return _hash_bytes(path.read_bytes())


def _stable_file_hash(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".xlsx":
        return _stable_xlsx_hash(path)
    if suffix == ".json":
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            stable = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            return _hash_bytes(stable.encode("utf-8"))
        except Exception:
            pass
    return _hash_bytes(path.read_bytes())


def _data_fingerprint_paths() -> list[Path]:
    month = TARGET[:7]
    paths: list[Path] = [
        PROJECT_ROOT / "wjx_data_tool" / "data" / "snapshots" / f"questionnaire_daily_snapshot_{TARGET}.xlsx",
        PROJECT_ROOT / "wjx_data_tool" / "data" / "increments" / f"questionnaire_daily_increment_{TARGET}.xlsx",
        PROJECT_ROOT / "wjx_data_tool" / "data" / "master" / "customer_questionnaire_master.xlsx",
        PROJECT_ROOT / "wjx_data_tool" / "data" / "master" / "monthly_stats.xlsx",
        PROJECT_ROOT / "wjx_data_tool" / "data" / "master" / "新课资源表.xlsx",
        PROJECT_ROOT / "course_hours_fetch" / "output" / f"sessions_summary_today_{TARGET}.csv",
        PROJECT_ROOT / "course_hours_fetch" / "output" / f"sessions_detail_today_{TARGET}.csv",
        PROJECT_ROOT / "course_hours_fetch" / "output" / f"sessions_summary_month_{month}.csv",
        PROJECT_ROOT / "course_hours_fetch" / "output" / f"sessions_detail_month_{month}.csv",
        PROJECT_ROOT / "output" / f"daily_tasks_{TARGET}.xlsx",
        PROJECT_ROOT / "output" / "processed_task_registry.json",
    ]

    daily_resource_dir = PROJECT_ROOT / "wjx_data_tool" / "data" / "master" / "每日资源"
    if daily_resource_dir.exists():
        paths.extend(sorted(daily_resource_dir.glob("*.xlsx")))

    raw_export_dir = PROJECT_ROOT / "wjx_data_tool" / "data" / "raw_exports" / TARGET
    if raw_export_dir.exists():
        paths.extend(sorted(raw_export_dir.glob("*.xlsx")))

    return paths


def data_fingerprint() -> dict[str, str]:
    result: dict[str, str] = {}
    for path in _data_fingerprint_paths():
        rel = str(path.relative_to(PROJECT_ROOT))
        if path.exists() and path.is_file():
            result[rel] = _stable_file_hash(path)
        else:
            result[rel] = "<missing>"
    return result


INPUT_FINGERPRINT_BEFORE = data_fingerprint()


# ════════════════════════════════════════════════
# Step 1: 问卷星数据（从 Mac mini 暂存区拉取）
# ════════════════════════════════════════════════
step_info = step("Step 1 / 4  问卷星数据拉取（Mac mini 暂存区）")

snap_dir = PROJECT_ROOT / "wjx_data_tool" / "data" / "snapshots"
snap_file = snap_dir / f"questionnaire_daily_snapshot_{TARGET}.xlsx"
is_today = (TARGET == date.today().isoformat())

if snap_file.exists() and not is_today:
    log(f"  [跳过] {TARGET} 快照已存在（历史日期）")
    finish_step(step_info, "skipped", f"{TARGET} 快照已存在")
else:
    ok = pull_from_staging("wjx_data/data", PROJECT_ROOT / "wjx_data_tool" / "data", "WJX 数据")
    if ok:
        finish_step(step_info, "success", "问卷星数据已从暂存区拉取")
    else:
        finish_step(step_info, "warning", "WJX 拉取失败，继续后续流程")

log("  ✓ 问卷星完成")


# ════════════════════════════════════════════════
# Step 2: 服务器图片任务处理（OCR + IWOD 录入）
# ════════════════════════════════════════════════
step_info = step("Step 2 / 4  服务器图片任务处理（OCR 识别 + IWOD 录入）")

log("  → 从服务器拉取待处理图片任务...")
ok = run("python image_task_runner.py --once")
if ok:
    validator_ok = run(f"python task_table_validator.py --date {TARGET} --fix --apply-corrections")
    if not validator_ok:
        log("  [提醒] 任务表校验未完成，请手动检查 output/daily_tasks 文件")
    finish_step(step_info, "success", "图片任务处理完成")
else:
    finish_step(step_info, "warning", "图片任务处理失败，继续后续流程")
log("  ✓ 图片任务处理完成")


# ════════════════════════════════════════════════
# Step 3: 课时数据（从 Mac mini 暂存区拉取）
# ════════════════════════════════════════════════
step_info = step("Step 3 / 4  IWOD 课时数据拉取（Mac mini 暂存区）")

month = TARGET[:7]
today_output = PROJECT_ROOT / "course_hours_fetch" / "output" / f"sessions_summary_today_{TARGET}.csv"
month_output = PROJECT_ROOT / "course_hours_fetch" / "output" / f"sessions_summary_month_{month}.csv"

# Mac mini 每小时采集一次，只要超过 1 小时就重新拉取
need_pull = True
if today_output.exists() and month_output.exists():
    mtime = datetime.fromtimestamp(today_output.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
    log(f"  [检查] 课时文件存在，最后更新: {mtime}")
    if today_output.stat().st_mtime > (datetime.now().timestamp() - 3600):
        log("  [跳过] 1小时内已拉取过")
        finish_step(step_info, "skipped", "1小时内已拉取过")
        need_pull = False

if need_pull:
    ok = pull_from_staging("course_hours", PROJECT_ROOT / "course_hours_fetch" / "output", "课时数据")
    if ok:
        finish_step(step_info, "success", "课时数据已从暂存区拉取")
        log("  ✓ 课时拉取完成")
    else:
        finish_step(step_info, "warning", "课时拉取失败，继续后续流程")
        log("  [警告] 课时数据拉取失败，使用本地现有数据")


# ════════════════════════════════════════════════
# Step 3: 汇总构建 + 上传服务器
# ════════════════════════════════════════════════
step_info = step("Step 4 / 4  汇总构建 JSON + 上传服务器")

input_fingerprint_after = data_fingerprint()
changed_inputs = [
    path
    for path, digest in input_fingerprint_after.items()
    if INPUT_FINGERPRINT_BEFORE.get(path) != digest
]

if not changed_inputs:
    finish_step(step_info, "skipped", "抓取数据无变化，跳过汇总和发布")
    log("  [跳过] 问卷星、课时和图片任务数据都未变化，不重复汇总和发布")
else:
    log("  [检测] 数据有变化，将执行汇总和发布")
    for path in changed_inputs[:20]:
        log(f"    changed: {path}")
    if len(changed_inputs) > 20:
        log(f"    ... plus {len(changed_inputs) - 20} more")

    log(f"  → 构建 JSON（基准日期 {TARGET}）...")
    ok = run(f"python build_all_json.py --date {TARGET}")
    if not ok:
        finish_step(step_info, "failed", "build_all_json.py 失败")
        STATUS["status"] = "failed"
        STATUS["finished_at"] = datetime.now().isoformat(timespec="seconds")
        write_status()
        log("  [错误] build_all_json.py 失败，请检查日志")
        sys.exit(1)
    log("  ✓ JSON 构建完成")

    # 上传到服务器：Windows 用 deploy_to_server.bat，类 Unix 用 deploy_to_server.sh
    log("  → 发布到服务器...")
    ok = run(deploy_command())
    if not ok:
        finish_step(step_info, "failed", "发布失败")
        STATUS["status"] = "failed"
        STATUS["finished_at"] = datetime.now().isoformat(timespec="seconds")
        write_status()
        log("  [错误] 发布失败，请检查 deploy_to_server.bat 输出")
        sys.exit(1)
    finish_step(step_info, "success", "汇总构建和发布完成")
    log("  ✓ 发布完成")


# ════════════════════════════════════════════════
STATUS["status"] = "success"
STATUS["finished_at"] = datetime.now().isoformat(timespec="seconds")
write_status()
log(f"\n{'='*50}")
log(f"  全部完成！目标日期: {TARGET}")
log(f"  工作台: http://lattehncs.xyz/staff-admin.html")
log(f"  日志文件: {LOG_FILE}")
log(f"  状态文件: {STATUS_FILE}")
log(f"{'='*50}\n")
