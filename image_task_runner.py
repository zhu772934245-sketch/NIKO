from pathlib import Path
from datetime import datetime
import requests
import subprocess
import sys
import time

from control_center.workflow_hooks import WorkflowTracker

# Windows GBK 终端无法打印部分 Unicode 字符（如 OCR 识别出的 »），
# 强制使用 UTF-8 并忽略无法编码的字符，避免 print 导致整个任务失败
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
from image_parser import parse_image_task
from task_to_excel_safe import append_task_to_excel
from iwod_service import IWODService
from store_utils import DEFAULT_STORE, normalize_store
from task_pipeline import execute_task as run_task, merge_store_from_sender

# 资源表路径（体验课客户写入）
sys.path.insert(0, str(Path(__file__).parent / "wjx_data_tool"))
from wjx_data_tool.config import DAILY_LEADS_DIR, NEW_COURSE_LEADS_FILE
from wjx_data_tool.config import STORE_CONFIG

# ====== 服务器配置 ======
SERVER_BASE_URL = "http://lattehncs.xyz"
PENDING_API = f"{SERVER_BASE_URL}/api/tasks/pending"
TASKS_API = f"{SERVER_BASE_URL}/api/tasks"
UPDATE_API = f"{SERVER_BASE_URL}/api/tasks/update"

DOWNLOAD_DIR = Path("server_downloads")
DOWNLOAD_DIR.mkdir(exist_ok=True)

POLL_INTERVAL = 10  # 秒


def _http_session() -> requests.Session:
    # Ignore machine-level proxy env vars to avoid localhost proxy hijack.
    session = requests.Session()
    session.trust_env = False
    return session


def run_runtime_sync() -> None:
    sync_script = Path(__file__).resolve().parent / "sync_runtime_to_server.py"
    if not sync_script.exists():
        print(f"[警告] 未找到同步脚本，跳过同步: {sync_script}")
        return

    result = subprocess.run(
        [sys.executable, str(sync_script), "--target", "all", "--today-only-runs"],
        cwd=str(sync_script.parent),
    )
    if result.returncode != 0:
        print(f"[警告] runtime 同步失败，退出码: {result.returncode}")
    else:
        print("[同步] runtime/workflow 已同步到服务器")


def build_image_task_tracker(server_task: dict) -> WorkflowTracker:
    task_id = server_task["id"]
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    sender = server_task.get("sender") or ""
    return WorkflowTracker(
        task_id=f"server_image_task_{task_id}",
        title=f"服务器图片任务 #{task_id}",
        source="server_upload",
        entrypoint="image_task_runner.py",
        run_id=f"server_image_task_{task_id}_{timestamp}",
        summary="开始处理服务器图片任务",
        context={
            "server_task_id": task_id,
            "image_url": server_task.get("image_url", ""),
            "sender": sender,
            "created_at": server_task.get("created_at", ""),
        },
    )


def normalize_task(task: dict) -> dict:
    normalized = dict(task)
    normalized["store"] = normalize_store(normalized.get("store"), default=DEFAULT_STORE)

    for key in ["phone", "card_name", "member_name"]:
        value = normalized.get(key)
        if isinstance(value, str):
            normalized[key] = value.strip()

    amount = normalized.get("amount")
    if isinstance(amount, str):
        amount = amount.strip()
        if amount:
            normalized["amount"] = float(amount)

    return normalized


def validate_task_fields(task: dict):
    action = task.get("action")

    if action in ["delay_card", "pause_card"]:
        required = ["phone", "card_name", "days"]
    elif action == "create_member_and_bind_card":
        required = ["phone", "card_name", "member_name", "amount"]
    else:
        required = []

    missing = [field for field in required if task.get(field) in [None, ""]]
    if missing:
        raise Exception(f"任务缺少必要字段: {', '.join(missing)}")


def fetch_pending_tasks():
    session = _http_session()
    resp = session.get(PENDING_API, timeout=30)
    if resp.status_code == 404:
        fallback = session.get(TASKS_API, timeout=30)
        fallback.raise_for_status()
        all_tasks = fallback.json()
        if not isinstance(all_tasks, list):
            raise Exception(f"tasks 接口返回不是 list：{all_tasks}")
        return [task for task in all_tasks if task.get("status") == "pending"]

    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, list):
        raise Exception(f"pending 接口返回不是 list：{data}")
    return data


def update_task_status(task_id: int, status: str, result: str = ""):
    payload = {
        "id": task_id,
        "status": status,
        "result": result,
    }
    resp = _http_session().post(UPDATE_API, json=payload, timeout=30)
    resp.raise_for_status()
    return resp.json()


def download_image(image_url: str, task_id: int) -> Path:
    suffix = Path(image_url).suffix or ".jpg"
    local_path = DOWNLOAD_DIR / f"task_{task_id}{suffix}"

    resp = _http_session().get(image_url, timeout=60)
    resp.raise_for_status()
    local_path.write_bytes(resp.content)
    return local_path


def execute_task(task: dict):
    task = normalize_task(task)
    validate_task_fields(task)
    service = IWODService(headless=True)
    phone = task.get("phone")
    card_name = task.get("card_name")
    days = task.get("days")
    name = task.get("member_name")
    store = normalize_store(task.get("store"), default=DEFAULT_STORE)

    if action == "delay_card":
        if not all([phone, card_name, days]):
            raise Exception("延期任务缺少必要字段")
        service.delay_card(
            store=store,
            phone=phone,
            delay_days=days,
            card_name=card_name,
            name=name,
        )
        return "延期执行完成"

    if action == "pause_card":
        if not all([phone, card_name, days]):
            raise Exception("停卡任务缺少必要字段")
        service.pause_card(
            store=store,
            phone=phone,
            pause_days=days,
            card_name=card_name,
            name=name,
        )
        return "停卡执行完成"

    if action == "create_member_and_bind_card":
        amount = task.get("amount")
        if not all([phone, card_name, name]) or amount in [None, ""]:
            raise Exception("开卡/绑卡任务缺少必要字段")
        service.create_member_and_bind_card(
            store=store,
            name=name,
            phone=phone,
            card_type=card_name,
            amount=amount,
        )
        return "开卡/绑卡执行完成"

    if action == "trial_record":
        return append_trial_to_leads(task)

    return "当前动作不自动执行，仅入表"


def _detect_store_display_name(store: str) -> str:
    """把 normalize_store 返回的内部名映射到资源表显示名。"""
    for display_name in STORE_CONFIG.keys():
        if display_name in store or store in display_name:
            return display_name
    return store


def append_trial_to_leads(task: dict) -> str:
    """把体验课客户数据补写到资源表（每日资源 + 新课资源表）。
    体验课客户是未成交客户，来源渠道标记为 体验课-{教练名}。
    """
    from openpyxl import load_workbook, Workbook

    name = task.get("member_name") or ""
    phone = task.get("phone") or ""
    store_raw = normalize_store(task.get("store"), default=DEFAULT_STORE)
    store = _detect_store_display_name(store_raw)
    coach = task.get("coach") or ""
    trial_date = task.get("trial_date") or datetime.now().strftime("%Y-%m-%d")
    today = datetime.now().strftime("%Y-%m-%d")
    # 来源：图片中提取的来源 > 体验课-教练名 > 体验课
    raw_source = task.get("source") or ""
    if raw_source:
        source = raw_source
    elif coach:
        source = f"体验课-{coach}"
    else:
        source = "体验课"

    if not name and not phone:
        return "体验课记录缺少客户姓名和联系方式，未写入资源表"

    # 每日资源表（按店铺）
    daily_file = DAILY_LEADS_DIR / f"{store}.xlsx"
    _append_to_leads_file(
        filepath=daily_file,
        headers=["日期", "姓名", "联系方式", "性别", "年龄",
                 "身高cm", "体重kg", "训练目标", "身体情况", "疼痛/伤病",
                 "来源渠道", "门店", "提交时间", "来源问卷"],
        row={
            "日期": today,
            "姓名": name,
            "联系方式": phone,
            "来源渠道": source,
            "门店": store,
            "提交时间": trial_date,
            "来源问卷": "体验课记录",
        },
    )

    # 新课资源表（汇总）
    _append_to_leads_file(
        filepath=NEW_COURSE_LEADS_FILE,
        headers=["录入日期", "姓名", "联系方式", "性别", "年龄",
                 "身高cm", "体重kg", "训练目标", "身体情况", "疼痛/伤病",
                 "来源渠道", "门店", "提交时间", "来源问卷", "跟进状态", "备注"],
        row={
            "录入日期": today,
            "姓名": name,
            "联系方式": phone,
            "来源渠道": source,
            "门店": store,
            "提交时间": trial_date,
            "来源问卷": "体验课记录",
            "跟进状态": "待跟进",
        },
    )

    return f"体验课客户 [{name} {phone}] 已补录到资源表，教练: {coach}，门店: {store}"


def _append_to_leads_file(filepath: Path, headers: list, row: dict):
    """向资源表追加一行，若文件不存在则创建。自动检查重复（同姓名+联系方式）。"""
    from openpyxl import load_workbook, Workbook

    if filepath.exists():
        wb = load_workbook(filepath)
        ws = wb.active
        existing_headers = [c.value for c in ws[1]]
        # 检查重复
        name_col = existing_headers.index("姓名") + 1 if "姓名" in existing_headers else None
        phone_col = existing_headers.index("联系方式") + 1 if "联系方式" in existing_headers else None
        if name_col and phone_col:
            for r in ws.iter_rows(min_row=2, values_only=True):
                if r[name_col-1] == row.get("姓名") and r[phone_col-1] == row.get("联系方式"):
                    print(f"  [跳过] {row.get('姓名')} {row.get('联系方式')} 已存在于 {filepath.name}")
                    return
    else:
        wb = Workbook()
        ws = wb.active
        ws.append(headers)

    # 按表头顺序写入
    current_headers = [c.value for c in ws[1]]
    new_row = [row.get(h, "") for h in current_headers]
    ws.append(new_row)
    wb.save(filepath)
    print(f"  [写入] {row.get('姓名')} → {filepath.name}")


def process_one_task(server_task: dict):
    task_id = server_task["id"]
    image_url = server_task["image_url"]
    # self_name: 上传者在 server_task 里通过 self_name 字段传入（可选）
    self_name = server_task.get("self_name") or None
    tracker = build_image_task_tracker(server_task)

    try:
        print(f"\n开始处理任务 #{task_id}")
        print(f"图片地址: {image_url}")
        if self_name:
            print(f"上传者（右侧消息归属）: {self_name}")

        update_task_status(task_id, "processing", "开始处理")

        tracker.start_step("download_image", message="下载服务器图片")
        local_image = download_image(image_url, task_id)
        tracker.add_artifact(str(local_image))
        tracker.finish_step("download_image", message="图片下载完成")
        print(f"图片已下载: {local_image}")

        # 优化2：parse_image_task 现在返回列表（可能含多条业务数据）
        tracker.start_step("parse_image_task", message="解析图片任务")
        parsed_tasks = parse_image_task(
            str(local_image),
            self_name=self_name,
            uploaded_at=server_task.get("created_at"),
        )
        tracker.finish_step(
            "parse_image_task",
            message=f"解析完成，共 {len(parsed_tasks)} 条记录",
            details={"parsed_count": len(parsed_tasks)},
        )
        print(f"识别到 {len(parsed_tasks)} 条业务记录")

        all_results = []
        has_error = False

        for i, parsed_task in enumerate(parsed_tasks, start=1):
            record_step = f"record_{i}"
            parsed_task = merge_store_from_sender(parsed_task, server_task.get("sender"))
            parsed_task["sender"] = server_task.get("sender")
            parsed_task["server_task_id"] = task_id
            tracker.start_step(
                record_step,
                message=f"处理第 {i} 条记录",
                details={"parsed_task": parsed_task},
            )
            print(f"\n── 第 {i} 条记录 ──")
            print("识别结果：", parsed_task)

            try:
                excel_path = append_task_to_excel(parsed_task)
                tracker.add_artifact(str(excel_path))
                print("已写入表格：", excel_path)

                result = run_task(parsed_task, headless=True)
                print(result)
                all_results.append(f"[{i}] {result}")
                tracker.finish_step(
                    record_step,
                    message=result,
                    details={"excel_path": str(excel_path)},
                )
            except Exception as e:
                err = str(e)
                print(f"第 {i} 条记录处理失败: {err}")
                all_results.append(f"[{i}] 失败: {err}")
                has_error = True
                tracker.finish_step(
                    record_step,
                    status="failed",
                    message=err,
                    details={"parsed_task": parsed_task},
                )

        final_result = " | ".join(all_results)
        # 只要有任何一条成功就标 done，全部失败才标 failed
        success_count = sum(1 for r in all_results if "失败" not in r)
        final_status = "done" if success_count > 0 else "failed"

        update_task_status(task_id, final_status, final_result)
        if final_status == "done":
            tracker.complete(
                status="done",
                summary=final_result,
                outputs={
                    "success_count": success_count,
                    "record_count": len(parsed_tasks),
                },
            )
        else:
            tracker.fail(
                summary="服务器图片任务失败",
                error=final_result or "全部记录处理失败",
                details={
                    "record_count": len(parsed_tasks),
                    "has_error": has_error,
                },
            )
    except Exception as exc:
        tracker.fail(
            summary="服务器图片任务异常中断",
            error=str(exc),
        )
        raise


def process_all_pending() -> tuple[int, int]:
    """一次性处理当前所有 pending 任务，返回 (成功数, 失败数)。"""
    tasks = fetch_pending_tasks()
    if not tasks:
        print("当前没有待处理任务")
        return 0, 0

    print(f"检测到 {len(tasks)} 个待处理任务")
    ok_count, fail_count = 0, 0
    for task in tasks:
        try:
            process_one_task(task)
            ok_count += 1
        except Exception as e:
            err = str(e)
            print(f"任务 #{task.get('id')} 处理失败: {err}")
            try:
                update_task_status(task["id"], "failed", err)
            except Exception as update_err:
                print("回写失败状态失败：", update_err)
            fail_count += 1
    return ok_count, fail_count


def main():
    # --once 模式：处理完当前所有任务后退出
    if "--once" in sys.argv:
        print("服务器图片任务处理（一次性模式）")
        ok, fail = process_all_pending()
        run_runtime_sync()
        print(f"\n处理完成：成功 {ok} / 失败 {fail}")
        return

    print("服务器图片任务轮询器已启动。")

    while True:
        try:
            tasks = fetch_pending_tasks()
            if tasks:
                print(f"\n检测到 {len(tasks)} 个待处理任务")
            else:
                print("\n当前没有待处理任务")

            for task in tasks:
                try:
                    process_one_task(task)
                except Exception as e:
                    err = str(e)
                    print(f"任务 #{task.get('id')} 处理失败: {err}")
                    try:
                        update_task_status(task["id"], "failed", err)
                    except Exception as update_err:
                        print("回写失败状态失败：", update_err)

            if tasks:
                run_runtime_sync()

        except KeyboardInterrupt:
            print("\n已手动停止。")
            break
        except Exception as e:
            print("轮询失败：", e)

        time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    main()
