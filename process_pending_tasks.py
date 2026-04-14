"""
One-time script to process all pending tasks from lattehncs.xyz:5000.
Downloads images, parses with OCR+AI, writes to Excel, updates server status.
Does NOT execute IWOD actions (backfill mode).
"""
import sys
import re
import requests
from pathlib import Path
from datetime import datetime

sys.path.insert(0, str(Path(__file__).resolve().parent))

SERVER_BASE = "http://lattehncs.xyz:5000"
UPDATE_URL = "http://lattehncs.xyz/api/tasks/update"  # port 80 works
DOWNLOAD_DIR = Path(__file__).parent / "server_downloads"
DOWNLOAD_DIR.mkdir(exist_ok=True)


def scrape_pending_tasks():
    resp = requests.get(f"{SERVER_BASE}/tasks", timeout=30)
    html = resp.text
    rows = re.findall(r'<tr>(.*?)</tr>', html, re.DOTALL)
    tasks = []
    for row in rows[1:]:
        cells = re.findall(r'<td[^>]*>(.*?)</td>', row, re.DOTALL)
        if len(cells) < 4:
            continue
        raw_id = re.sub(r'<[^>]+>', '', cells[0]).strip()
        sender = re.sub(r'<[^>]+>', '', cells[1]).strip() if len(cells) > 1 else ''
        url_m = re.search(r'href="([^"]+)"', cells[2]) if len(cells) > 2 else None
        url = url_m.group(1) if url_m else ''
        status = re.sub(r'<[^>]+>', '', cells[3]).strip() if len(cells) > 3 else ''
        created = re.sub(r'<[^>]+>', '', cells[5]).strip() if len(cells) > 5 else ''
        if raw_id and url and ('等待' in status or 'pending' in status.lower()):
            tasks.append({
                'id': int(raw_id),
                'sender': sender,
                'image_url': url,
                'status': 'pending',
                'created_at': created,
            })
    return tasks


def update_status(task_id, status, result=""):
    try:
        r = requests.post(UPDATE_URL, json={"id": task_id, "status": status, "result": result}, timeout=15)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        print(f"  [警告] 更新状态失败: {e}")
        return {}


def download_image(url, task_id):
    suffix = Path(url).suffix or ".png"
    path = DOWNLOAD_DIR / f"task_{task_id}{suffix}"
    if path.exists():
        return path
    r = requests.get(url, timeout=60)
    r.raise_for_status()
    path.write_bytes(r.content)
    return path


def main():
    from image_parser import parse_image_task
    from task_to_excel_safe import append_task_to_excel
    from task_pipeline import merge_store_from_sender

    tasks = scrape_pending_tasks()
    print(f"找到 {len(tasks)} 个待处理任务")

    ok = 0
    fail = 0

    for task in tasks:
        task_id = task['id']
        image_url = task['image_url']
        sender = task.get('sender') or ''
        print(f"\n── 任务 #{task_id} ({task.get('created_at')}) ──")
        print(f"  图片: {image_url}")

        update_status(task_id, "processing", "开始处理")

        try:
            local_img = download_image(image_url, task_id)
            print(f"  已下载: {local_img.name}")

            parsed_tasks = parse_image_task(
                str(local_img),
                self_name=None,
                uploaded_at=task.get("created_at"),
            )
            print(f"  识别到 {len(parsed_tasks)} 条记录")

            results = []
            for i, pt in enumerate(parsed_tasks, 1):
                pt = merge_store_from_sender(pt, sender)
                pt['sender'] = sender
                pt['server_task_id'] = task_id
                print(f"    [{i}] {pt.get('action','?')} | {pt.get('member_name','?')} | {pt.get('store','?')} | {pt.get('amount','?')}")
                try:
                    excel_path = append_task_to_excel(pt)
                    print(f"    已写入: {Path(excel_path).name}")
                    results.append(f"[{i}] 入表成功")
                except Exception as e:
                    print(f"    写入失败: {e}")
                    results.append(f"[{i}] 入表失败: {e}")

            final = " | ".join(results) or "识别完成"
            update_status(task_id, "done", final)
            ok += 1

        except Exception as e:
            msg = str(e)
            print(f"  处理失败: {msg}")
            update_status(task_id, "failed", msg)
            fail += 1

    print(f"\n完成: 成功 {ok} / 失败 {fail}")


if __name__ == "__main__":
    main()
