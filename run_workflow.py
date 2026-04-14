"""
一键全量工作流（不含自动回复）
执行顺序：
  1. 清空今日本地中间文件
  2. 问卷星全链路（快照 → 新增量 → 下载明细 → 合并总表）
     --use-mac-mini 模式：从服务器暂存区拉取 Mac mini 采集结果，跳过本地采集
  3. IWOD 约课系统课时抓取（今日 + 本月）
     --use-mac-mini 模式：同上，从暂存区拉取
  4. [等待] 通知操作员上传图片，确认后继续
  5. 服务器图片任务处理（一次性，非轮询）
  6. 汇总 JSON（三线合并 → 网页数据）
  7. 启动本地预览服务器（localhost:8080）

用法：
  python run_workflow.py               # 主机本地采集（默认）
  python run_workflow.py --use-mac-mini  # 拉取 Mac mini 数据，跳过本地浏览器采集
"""
from __future__ import annotations

import http.server
import importlib
import shutil
import subprocess
import sys
import threading
import webbrowser
from datetime import date, datetime
from pathlib import Path

from control_center.workflow_hooks import WorkflowTracker

PROJECT_ROOT = Path(__file__).resolve().parent
TODAY = date.today().isoformat()
MONTH = TODAY[:7]

USE_MAC_MINI = "--use-mac-mini" in sys.argv

sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "course_hours_fetch"))


def log(msg: str) -> None:
    ts = datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


def hr(title: str = "") -> None:
    line = "=" * 60
    if title:
        print(f"\n{line}\n  {title}\n{line}", flush=True)
    else:
        print(line, flush=True)


def build_tracker() -> WorkflowTracker:
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    return WorkflowTracker(
        task_id=f"daily_workflow_{TODAY}",
        title=f"LATTE 每日工作流 {TODAY}",
        source="main_host",
        entrypoint="run_workflow.py",
        run_id=run_id,
        summary="开始执行每日工作流",
        context={
            "target_date": TODAY,
            "use_mac_mini": USE_MAC_MINI,
        },
    )


def run_tracked_step(
    tracker: WorkflowTracker,
    step_name: str,
    message: str,
    fn,
    *args,
    **kwargs,
):
    tracker.start_step(step_name, message=message)
    try:
        result = fn(*args, **kwargs)
    except Exception as exc:
        tracker.finish_step(
            step_name,
            status="failed",
            message=str(exc),
        )
        raise
    tracker.finish_step(step_name, message=f"{message}完成")
    return result


def record_default_artifacts(tracker: WorkflowTracker) -> None:
    for path in [
        PROJECT_ROOT / "cloud" / "data" / "workflow-status.json",
        PROJECT_ROOT / "cloud" / "data" / "workflow-latest.log",
        PROJECT_ROOT / "cloud" / "data" / "staff-aggregates.json",
        PROJECT_ROOT / "cloud" / "data" / "staff-admin-course-hours.json",
        PROJECT_ROOT / "cloud" / "data" / "staff-resources.json",
        PROJECT_ROOT / "cloud" / "data" / "staff-revenue.json",
    ]:
        if path.exists():
            tracker.add_artifact(str(path))


# ──────────────────────────────────────────────
# Step 1: 清空今日中间文件
# ──────────────────────────────────────────────

def clear_today_files() -> None:
    hr("Step 1 · 清空今日中间文件")

    targets: list[Path] = []

    # course_hours_fetch/output
    for p in (PROJECT_ROOT / "course_hours_fetch" / "output").glob("*.csv"):
        targets.append(p)

    # output/*.xlsx (daily_tasks) + sessions csv
    for p in (PROJECT_ROOT / "output").glob("daily_tasks_*.xlsx"):
        targets.append(p)
    for p in (PROJECT_ROOT / "output").glob("sessions_*.csv"):
        targets.append(p)

    # wjx 增量 / 快照
    for p in (PROJECT_ROOT / "wjx_data_tool" / "data" / "increments").glob("*.xlsx"):
        targets.append(p)
    for p in (PROJECT_ROOT / "wjx_data_tool" / "data" / "snapshots").glob("*.xlsx"):
        targets.append(p)

    # wjx 今日 raw_exports
    raw_today = PROJECT_ROOT / "wjx_data_tool" / "data" / "raw_exports" / TODAY
    if raw_today.exists():
        targets.append(raw_today)

    for t in targets:
        if t.is_dir():
            shutil.rmtree(t)
            log(f"  删除目录: {t.relative_to(PROJECT_ROOT)}")
        elif t.exists():
            t.unlink()
            log(f"  删除文件: {t.relative_to(PROJECT_ROOT)}")

    log(f"清空完成，共处理 {len(targets)} 项")


# ──────────────────────────────────────────────
# Step 2: 问卷星全链路 / Mac mini 拉取
# ──────────────────────────────────────────────

def run_wjx() -> None:
    hr("Step 2 · 问卷星数据抓取（全链路）")
    import wjx_data_tool.main as wjx
    importlib.reload(wjx)
    wjx.run_all()


def pull_from_mac_mini() -> None:
    """从服务器暂存区拉取 Mac mini 采集结果（替代本地采集）"""
    hr("Step 2+3 · 拉取 Mac mini 采集数据（WJX + 课时）")

    SERVER = "admin@lattehncs.xyz"
    SYNC_BASE = "latte_sync"

    # 检查服务器暂存区状态
    try:
        r = subprocess.run(
            ["ssh", SERVER, f"cat ~/{SYNC_BASE}/last_sync.txt"],
            capture_output=True, text=True, timeout=15,
        )
        log(f"  服务器暂存区状态: {r.stdout.strip()}")
    except Exception as e:
        log(f"  [警告] 无法连接服务器: {e}，回退到本地采集")
        run_wjx(); run_iwod_sessions(); return

    wjx_dest = PROJECT_ROOT / "wjx_data_tool" / "data"
    course_dest = PROJECT_ROOT / "course_hours_fetch" / "output"
    wjx_dest.mkdir(parents=True, exist_ok=True)
    course_dest.mkdir(parents=True, exist_ok=True)

    ok = True
    for remote, local in [
        (f"{SERVER}:~/{SYNC_BASE}/wjx_data/data/.", str(wjx_dest)),
        (f"{SERVER}:~/{SYNC_BASE}/course_hours/.", str(course_dest)),
    ]:
        label = "WJX" if "wjx" in remote else "课时"
        log(f"  拉取 {label} 数据...")
        r = subprocess.run(
            ["scp", "-r", "-o", "StrictHostKeyChecking=no", remote, local],
            timeout=120,
        )
        if r.returncode != 0:
            log(f"  [警告] {label} 拉取失败 (exit {r.returncode})")
            ok = False
        else:
            log(f"  {label} 数据已拉取")

    if not ok:
        log("  [警告] 部分拉取失败，回退到本地采集")
        run_wjx(); run_iwod_sessions()
    else:
        log("  Mac mini 数据拉取完成")


# ──────────────────────────────────────────────
# Step 3: IWOD 课时抓取（今日 + 本月）
# ──────────────────────────────────────────────

def run_iwod_sessions() -> None:
    hr("Step 3 · IWOD 约课系统课时抓取（今日 + 本月）")

    iwod_script = PROJECT_ROOT / "course_hours_fetch" / "iwod_fetch_sessions.py"

    for period in ["today", "month"]:
        log(f"  → 抓取 {period} ...")
        result = subprocess.run(
            [sys.executable, str(iwod_script), "--period", period],
            cwd=str(PROJECT_ROOT),
        )
        if result.returncode != 0:
            log(f"  [警告] IWOD {period} 抓取异常，退出码 {result.returncode}")
        else:
            log(f"  → {period} 抓取完成")


# ──────────────────────────────────────────────
# Step 4: 等待操作员上传图片
# ──────────────────────────────────────────────

def wait_for_image_upload() -> bool:
    """检查服务器待处理任务；若为空，提示操作员上传图片后确认。"""
    hr("Step 4 · 图片任务准备")
    try:
        import requests
        resp = requests.get("http://lattehncs.xyz/api/tasks/pending", timeout=10)
        tasks = resp.json() if resp.ok else []
    except Exception as e:
        log(f"  [警告] 无法连接服务器: {e}")
        tasks = []

    if tasks:
        log(f"  服务器已有 {len(tasks)} 个待处理图片任务，直接开始处理")
        return True

    print()
    print("  ╔══════════════════════════════════════════════════════╗")
    print("  ║  当前服务器无待处理图片任务                         ║")
    print("  ║                                                      ║")
    print("  ║  请到以下地址上传今日业绩截图：                     ║")
    print("  ║  http://lattehncs.xyz/upload                        ║")
    print("  ║                                                      ║")
    print("  ║  上传完成后，按回车键继续...                        ║")
    print("  ╚══════════════════════════════════════════════════════╝")
    print()
    input("  → 上传完成后按回车继续: ")
    return True


# ──────────────────────────────────────────────
# Step 5: 服务器图片任务处理（一次性）
# ──────────────────────────────────────────────

def run_image_tasks() -> None:
    hr("Step 5 · 服务器图片任务处理")
    from image_parser import parse_image_task
    from task_to_excel_safe import append_task_to_excel
    from task_pipeline import execute_task as run_task, merge_store_from_sender
    from image_task_runner import (
        fetch_pending_tasks,
        download_image,
        update_task_status,
    )

    try:
        tasks = fetch_pending_tasks()
    except Exception as e:
        log(f"  [错误] 无法获取任务列表: {e}")
        return

    if not tasks:
        log("  无待处理图片任务，跳过")
        return

    log(f"  检测到 {len(tasks)} 个待处理任务")
    ok, fail = 0, 0

    for server_task in tasks:
        task_id = server_task["id"]
        image_url = server_task.get("image_url", "")
        log(f"\n  ── 任务 #{task_id}")
        log(f"     图片: {image_url}")

        try:
            update_task_status(task_id, "processing", "开始处理")
            local_image = download_image(image_url, task_id)

            parsed = merge_store_from_sender(
                parse_image_task(str(local_image)),
                server_task.get("sender"),
            )
            parsed["sender"] = server_task.get("sender")
            parsed["server_task_id"] = task_id

            action = parsed.get("action") or "无"
            coach = parsed.get("coach") or "-"
            member = parsed.get("member_name") or "-"
            store = parsed.get("store") or "-"
            log(f"     识别: action={action}  coach={coach}  member={member}  store={store}")

            excel_path = append_task_to_excel(parsed)
            log(f"     入表: {Path(excel_path).name}")

            result = run_task(parsed, headless=False)
            log(f"     执行: {result}")
            update_task_status(task_id, "done", result)
            ok += 1

        except Exception as e:
            err = str(e)
            log(f"     [失败] {err}")
            try:
                update_task_status(task_id, "failed", err)
            except Exception:
                pass
            fail += 1

    log(f"\n  图片处理完成: 成功 {ok} / 失败 {fail}")


# ──────────────────────────────────────────────
# Step 6: 汇总 JSON
# ──────────────────────────────────────────────

def run_build_json() -> None:
    hr("Step 6 · 汇总生成 JSON 数据文件")
    import build_all_json
    importlib.reload(build_all_json)
    build_all_json.main()


def run_sync_runtime_to_server() -> None:
    hr("Step 6.5 · 同步 runtime/workflow 到服务器")
    sync_script = PROJECT_ROOT / "sync_runtime_to_server.py"
    if not sync_script.exists():
        raise FileNotFoundError(f"同步脚本不存在: {sync_script}")

    result = subprocess.run(
        [sys.executable, str(sync_script), "--target", "all"],
        cwd=str(PROJECT_ROOT),
    )
    if result.returncode != 0:
        raise RuntimeError(f"同步到服务器失败，退出码: {result.returncode}")


# ──────────────────────────────────────────────
# Step 7: 本地预览服务器
# ──────────────────────────────────────────────

def start_local_server(port: int = 8080) -> None:
    hr("Step 7 · 启动本地预览服务器")

    cloud_dir = PROJECT_ROOT / "cloud"

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(cloud_dir), **kwargs)

        def log_message(self, fmt, *args):  # 静默日志
            pass

    def serve():
        with http.server.HTTPServer(("", port), Handler) as httpd:
            httpd.serve_forever()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()

    log(f"  本地服务器已启动: http://localhost:{port}")
    log(f"  管理仪表盘: http://localhost:{port}/staff-admin.html")
    log(f"  新增资源:   http://localhost:{port}/staff-resources.html")

    # 自动打开浏览器
    webbrowser.open(f"http://localhost:{port}/staff-admin.html")

    print()
    print("  按 Ctrl+C 停止服务器")
    try:
        thread.join()
    except KeyboardInterrupt:
        log("  服务器已停止")


# ──────────────────────────────────────────────
# 主入口
# ──────────────────────────────────────────────

def main() -> None:
    tracker = build_tracker()
    hr(f"LATTE 全量工作流  {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    if USE_MAC_MINI:
        log("  模式: Mac mini 协同（拉取远端采集数据）")
    else:
        log("  模式: 主机本地采集")

    try:
        run_tracked_step(
            tracker,
            "step_1_clear_today_files",
            "清空今日中间文件",
            clear_today_files,
        )

        if USE_MAC_MINI:
            run_tracked_step(
                tracker,
                "step_2_3_pull_mac_mini",
                "拉取 Mac mini 采集数据",
                pull_from_mac_mini,
            )
        else:
            run_tracked_step(
                tracker,
                "step_2_run_wjx",
                "执行问卷星全链路",
                run_wjx,
            )
            run_tracked_step(
                tracker,
                "step_3_run_iwod_sessions",
                "执行 IWOD 课时抓取",
                run_iwod_sessions,
            )

        run_tracked_step(
            tracker,
            "step_4_wait_for_image_upload",
            "等待图片任务准备完成",
            wait_for_image_upload,
        )
        run_tracked_step(
            tracker,
            "step_5_run_image_tasks",
            "处理服务器图片任务",
            run_image_tasks,
        )
        run_tracked_step(
            tracker,
            "step_6_build_json",
            "构建汇总 JSON",
            run_build_json,
        )
        run_tracked_step(
            tracker,
            "step_6b_sync_runtime_to_server",
            "同步 runtime/workflow 到服务器",
            run_sync_runtime_to_server,
        )
        record_default_artifacts(tracker)
        tracker.update_summary("每日工作流完成，准备启动本地预览服务")
        tracker.start_step("step_7_start_local_server", message="启动本地预览服务")
        try:
            start_local_server()
        finally:
            tracker.finish_step("step_7_start_local_server", message="本地预览服务已停止")
        tracker.complete(
            status="done",
            summary="每日工作流完成",
            outputs={"preview_url": "http://localhost:8080/staff-admin.html"},
        )
        hr(f"全部完成  {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    except Exception as exc:
        tracker.fail(
            summary="每日工作流失败",
            error=str(exc),
        )
        raise


if __name__ == "__main__":
    main()
