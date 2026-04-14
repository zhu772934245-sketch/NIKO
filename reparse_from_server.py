"""
从服务器拉取所有图片，用 Claude Vision 重新解析，写入 Excel。
- 不执行 IWOD 录入/停卡/延期操作
- 自动去重（同 image_url 只处理一次）
- 覆盖本地 output/ 数据

用法：
    python reparse_from_server.py --api-key sk-ant-xxx
    或设置环境变量 ANTHROPIC_API_KEY 后直接运行
"""
import argparse
import base64
import json
import os
import re
import sys
from datetime import date, timedelta
from pathlib import Path

import requests

# ── 路径 ──────────────────────────────────────────────────
ROOT = Path(__file__).parent
OUTPUT_DIR = ROOT / "output"
DOWNLOAD_DIR = ROOT / "server_downloads" / "reparse"
RESULTS_FILE = ROOT / "reparse_results.json"
SERVER_TASKS_META = ROOT / "server_tasks_meta.json"

OUTPUT_DIR.mkdir(exist_ok=True)
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

# ── 常量 ──────────────────────────────────────────────────
WEEKDAY_MAP = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}

STORE_PATTERNS = [
    (re.compile(r"运动艺术空间"), "LATTE 运动艺术空间"),
    (re.compile(r"拿铁|私教"), "LATTE拿铁私教健身"),
]

# Claude Vision 提示词
VISION_PROMPT = """你是健身房运营助手，分析这张微信群截图，按固定格式提取业务数据。

输出规则（严格 JSON，不要解释）：

1. 如果图中出现"体验课情况"或"体验情况"关键词：
   {"action":"trial_record","name":"客户姓名或null","coach":"体验情况关键词上方最近的教练名或null","source":"来源或null","group_name":"截图顶部的微信群名称或null"}

2. 如果图中有"姓名："+"卡种："+"金额："（或"金："）同时出现：
   {"action":"create_member_and_bind_card","name":"姓名","phone":"手机号或null","card":"卡种","amount":数字,"source":"来源或null","coach":"报单消息上方最近的教练名或null","group_name":"截图顶部的微信群名称或null","timestamp":"消息旁边的时间戳原文，如'4月8日16:01'或'星期二18:32'或'16:01'"}

3. 如果图中出现"停卡"：
   {"action":"pause_card","name":"姓名或null","phone":"手机号或null","card":"卡种或null","days":天数或null,"coach":"教练或null","group_name":"群名称或null","timestamp":"时间戳"}

4. 如果图中出现"延期"：
   {"action":"delay_card","name":"姓名或null","phone":"手机号或null","card":"卡种或null","days":天数或null,"coach":"教练或null","group_name":"群名称或null","timestamp":"时间戳"}

5. 如果图中有多条独立记录，返回数组 [...]，否则返回单个 {...}

6. 无法识别任何业务数据返回：{"action":null}

金额字段说明：只取数字部分，括号内的分单信息忽略（如"7680(前前3 盟盟7)"只取7680）。
时间戳说明：只取紧贴业务消息的那行时间，不要支付凭证里的时间。
"""


# ── 工具函数 ──────────────────────────────────────────────

def detect_store(group_name: str | None) -> str:
    if not group_name:
        return ""
    for pattern, store in STORE_PATTERNS:
        if pattern.search(group_name):
            return store
    # 默认拿铁（不含运动艺术空间的群）
    if "latte" in group_name.lower() or "拿铁" in group_name:
        return "LATTE拿铁私教健身"
    return ""


def resolve_business_date(timestamp: str | None, upload_date_str: str) -> str:
    if not upload_date_str:
        return ""
    try:
        upload = date.fromisoformat(upload_date_str[:10])
    except ValueError:
        return upload_date_str[:10]

    if not timestamp:
        return upload.isoformat()

    # 完整日期 2026-04-08
    m = re.search(r"(20\d{2})[-/年](\d{1,2})[-/月](\d{1,2})", timestamp)
    if m:
        y, mo, d_ = int(m.group(1)), int(m.group(2)), int(m.group(3))
        return f"{y:04d}-{mo:02d}-{d_:02d}"

    # 月日 4月8日
    m = re.search(r"(\d{1,2})月(\d{1,2})[日号]", timestamp)
    if m:
        mo, d_ = int(m.group(1)), int(m.group(2))
        return f"{upload.year:04d}-{mo:02d}-{d_:02d}"

    # 星期X
    m = re.search(r"星期([一二三四五六日天])", timestamp)
    if m:
        target_wd = WEEKDAY_MAP[m.group(1)]
        delta = (upload.weekday() - target_wd) % 7
        if delta == 0:
            delta = 7
        return (upload - timedelta(days=delta)).isoformat()

    # 只有时间 → 上传日期
    return upload.isoformat()


def download_image(url: str, task_id) -> Path:
    suffix = Path(url).suffix or ".png"
    local = DOWNLOAD_DIR / f"task_{task_id}{suffix}"
    if local.exists():
        return local
    resp = requests.get(url, timeout=60)
    resp.raise_for_status()
    local.write_bytes(resp.content)
    return local


def call_claude_vision(image_path: Path, api_key: str) -> list[dict]:
    import anthropic
    client = anthropic.Anthropic(api_key=api_key)

    image_data = base64.standard_b64encode(image_path.read_bytes()).decode()
    suffix = image_path.suffix.lower()
    media_type = {"jpg": "image/jpeg", "jpeg": "image/jpeg",
                  "png": "image/png", "gif": "image/gif",
                  "webp": "image/webp"}.get(suffix.lstrip("."), "image/png")

    msg = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=1024,
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "base64",
                                              "media_type": media_type,
                                              "data": image_data}},
                {"type": "text", "text": VISION_PROMPT},
            ],
        }],
    )
    raw = msg.content[0].text.strip()
    # 去掉 markdown 代码块
    raw = re.sub(r"^```[a-z]*\n?", "", raw)
    raw = re.sub(r"\n?```$", "", raw)
    parsed = json.loads(raw)
    return parsed if isinstance(parsed, list) else [parsed]


# ── Excel 写入 ────────────────────────────────────────────

HEADERS = ["日期", "业务日期", "教练", "会员", "手机号", "卡种",
           "金额", "操作", "优先级", "门店", "来源", "问卷匹配",
           "图片路径", "原始数据"]


def _load_or_create(path: Path):
    from openpyxl import Workbook, load_workbook
    if path.exists():
        wb = load_workbook(path)
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
        headers = list(rows[0]) if rows else HEADERS
        data = [dict(zip(headers, r)) for r in rows[1:] if any(c for c in r)]
        return wb, ws, data, headers
    wb = Workbook()
    ws = wb.active
    ws.append(HEADERS)
    return wb, ws, [], HEADERS


def _row_key(r: dict) -> tuple:
    return (str(r.get("会员", "") or ""), str(r.get("手机号", "") or ""),
            str(r.get("卡种", "") or ""), str(r.get("金额", "") or ""),
            str(r.get("业务日期", "") or ""))


def write_to_excel(record: dict, business_date: str, upload_date: str):
    path = OUTPUT_DIR / f"daily_tasks_{business_date}.xlsx"
    wb, ws, existing, headers = _load_or_create(path)

    new_row = {
        "日期": upload_date[:10],
        "业务日期": business_date,
        "教练": record.get("coach") or "",
        "会员": record.get("name") or "",
        "手机号": record.get("phone") or "",
        "卡种": record.get("card") or "",
        "金额": record.get("amount") or "",
        "操作": record.get("action") or "",
        "优先级": None,
        "门店": record.get("store") or "",
        "来源": record.get("source") or "",
        "问卷匹配": "",
        "图片路径": record.get("image_path") or "",
        "原始数据": json.dumps(record, ensure_ascii=False),
    }

    # 去重：同业务日期同会员同卡种同金额不重复写
    key = _row_key(new_row)
    if any(_row_key(e) == key for e in existing):
        return path, "skipped"

    ws.append([new_row.get(h, "") for h in HEADERS])
    wb.save(path)
    return path, "written"


# ── 主流程 ────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--api-key", default="")
    parser.add_argument("--dry-run", action="store_true", help="只解析不写 Excel")
    args = parser.parse_args()

    api_key = args.api_key or os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        # 自动读取 Claude Code 本地 OAuth token
        cred_path = Path.home() / ".claude" / ".credentials.json"
        if cred_path.exists():
            try:
                cred = json.loads(cred_path.read_text(encoding="utf-8"))
                api_key = cred["claudeAiOauth"]["accessToken"]
                print(f"使用本地 Claude Code 账号 token")
            except Exception as e:
                print(f"读取本地 token 失败: {e}")
    if not api_key:
        print("错误：找不到 API Key")
        sys.exit(1)
    args.api_key = api_key

    tasks_meta = json.loads(SERVER_TASKS_META.read_text(encoding="utf-8"))
    print(f"共 {len(tasks_meta)} 条服务器任务")

    # 去重：同 image_url 只处理一次
    seen_urls: set[str] = set()
    unique_tasks = []
    for t in tasks_meta:
        url = t.get("image_url", "")
        if url and url not in seen_urls:
            seen_urls.add(url)
            unique_tasks.append(t)
    print(f"去重后 {len(unique_tasks)} 条（跳过 {len(tasks_meta) - len(unique_tasks)} 条重复）")

    results = []
    written = skipped = failed = 0

    for i, task in enumerate(unique_tasks, 1):
        task_id = task["task_id"]
        image_url = task["image_url"]
        sender = task.get("sender", "")
        created_at = task.get("created_at", "")
        upload_date = created_at[:10] if created_at else ""

        print(f"\n[{i}/{len(unique_tasks)}] task={task_id} sender={sender} uploaded={upload_date}")

        try:
            # 1. 下载图片
            img_path = download_image(image_url, task_id)
            print(f"  图片: {img_path.name}")

            # 2. Claude Vision 解析
            records = call_claude_vision(img_path, args.api_key)
            print(f"  识别到 {len(records)} 条记录")

            for rec in records:
                action = rec.get("action")
                if not action:
                    print(f"  → 无业务数据，跳过")
                    continue

                # 补充门店
                if not rec.get("store"):
                    rec["store"] = detect_store(rec.get("group_name"))

                # 解析业务日期
                biz_date = resolve_business_date(rec.get("timestamp"), upload_date)
                if not biz_date:
                    biz_date = upload_date

                rec["image_path"] = str(img_path)
                rec["sender"] = sender

                print(f"  → {action} | {rec.get('name')} | {rec.get('card')} | "
                      f"{rec.get('amount')} | {rec.get('store')} | biz={biz_date}")

                if not args.dry_run:
                    path, status = write_to_excel(rec, biz_date, upload_date)
                    if status == "written":
                        written += 1
                        print(f"  [写入] {path.name}")
                    else:
                        skipped += 1
                        print(f"  [跳过] 重复")

            results.append({"task_id": task_id, "records": records, "status": "ok"})

        except Exception as e:
            print(f"  [失败] {e}")
            results.append({"task_id": task_id, "status": "error", "error": str(e)})
            failed += 1

    # 保存结果
    RESULTS_FILE.write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(f"\n{'='*50}")
    print(f"完成：写入 {written} 条 | 跳过重复 {skipped} 条 | 失败 {failed} 条")
    print(f"结果已保存到 {RESULTS_FILE}")


if __name__ == "__main__":
    main()
