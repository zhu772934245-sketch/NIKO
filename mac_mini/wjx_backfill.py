"""
WJX 历史数据补录脚本
======================
下载问卷星全量答卷 → 按提交日期分组 → 写入 raw_exports/YYYY-MM-DD/ → 重跑 merge_master

用法（在 Mac mini 上运行）：
    cd /Users/niko/ai_worker
    source venv/bin/activate
    python mac_mini/wjx_backfill.py --start 2026-04-01 --end 2026-04-12

原理：
  - 正常 download_detail.py 会点"当日"tab 只下载当天新增
  - 本脚本跳过"当日"tab，直接下载全量 Excel
  - 解析每行的"提交时间"字段，按日期分组存储
  - 对每个有新数据的日期调用 merge_customer_master()
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
import time
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

# 确保能 import wjx_data_tool
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from wjx_data_tool.config import (
    HEADLESS,
    RAW_EXPORT_DIR,
    SNAPSHOT_DIR,
    STORAGE_STATE_FILE,
    TARGET_QUESTIONNAIRE_KEYWORDS,
    STORE_CONFIG,
)
from wjx_data_tool.excel_utils import read_rows
from wjx_data_tool.logger import get_logger
from wjx_data_tool.merge_master import merge_customer_master

logger = get_logger("wjx_backfill")


# ──────────────────────────────────────────────
# 下载全量 Excel（不点"当日"tab）
# ──────────────────────────────────────────────

def _get_oss_url_full(page, activity_id: str) -> str | None:
    """下载全量答卷（不筛选当日），通过拦截 AJAX 响应拿 OSS URL。"""
    oss_url: str | None = None

    def on_response(resp):
        nonlocal oss_url
        if oss_url or f"activity={activity_id}&reportid=0&dw=1" not in resp.url:
            return
        try:
            raw = resp.body().decode("utf-8", errors="replace")
            url = raw.split("\xa7")[0].strip()
            if url.startswith("http"):
                oss_url = url
        except Exception:
            pass

    page.on("response", on_response)
    try:
        page.evaluate(
            "() => { const cb = document.getElementById('checkall'); "
            "if(cb){ cb.checked=true; cb.dispatchEvent(new Event('change',{bubbles:true})); "
            "cb.dispatchEvent(new Event('click',{bubbles:true})); } }"
        )
        page.wait_for_timeout(800)

        dl_btn = page.locator("[class*=down]").filter(has_text="下载答卷数据").first
        dl_btn.wait_for(state="visible", timeout=8000)
        dl_btn.click()
        page.wait_for_timeout(400)

        page.get_by_text("按文本下载Excel").first.click(force=True)
        page.wait_for_timeout(4000)
    except Exception as exc:
        logger.error("触发下载失败 [%s]: %s", activity_id, exc)
    finally:
        page.remove_listener("response", on_response)

    return oss_url


def _download_full_export(page, activity_id: str, qname: str, tmp_dir: Path) -> Path | None:
    """进入答卷报告页，下载全量 Excel，保存到 tmp_dir。"""
    import requests as http_requests
    report_url = f"https://www.wjx.cn/wjx/activitystat/showresult.aspx?activity={activity_id}&reportid=0"
    page.goto(report_url)
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(2000)

    body = page.locator("body").inner_text()
    if "未登录" in body or "请先登录" in body:
        raise RuntimeError("SESSION_EXPIRED")

    oss_url = _get_oss_url_full(page, activity_id)
    if not oss_url:
        logger.warning("[%s] 未获取到下载链接", qname)
        return None

    safe_name = re.sub(r'[\\/:*?"<>|]', "_", qname)[:60]
    out_path = tmp_dir / f"{safe_name}.xlsx"
    try:
        resp = http_requests.get(oss_url, timeout=60)
        resp.raise_for_status()
        out_path.write_bytes(resp.content)
        logger.info("[%s] 全量下载成功: %s (%d bytes)", qname, out_path.name, len(resp.content))
        return out_path
    except Exception as exc:
        logger.error("[%s] 下载失败: %s", qname, exc)
        return None


# ──────────────────────────────────────────────
# 解析并按日期分组
# ──────────────────────────────────────────────

def _parse_date(value: str) -> str | None:
    """从提交时间字段解析出 YYYY-MM-DD。"""
    if not value:
        return None
    # 2026-04-01 10:23:45 or 2026/04/01 10:23:45
    m = re.search(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", value)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return None


def split_by_date(file_path: Path, start_date: str, end_date: str) -> dict[str, list[dict]]:
    """读取全量 Excel，按提交日期分组，只保留 [start_date, end_date] 范围内的行。"""
    from openpyxl import load_workbook
    rows = read_rows(file_path)
    if not rows:
        return {}

    # 找提交时间列（标准化后）
    submit_key = None
    for k in rows[0].keys():
        if re.search(r"提交|填写|时间", k):
            submit_key = k
            break

    if not submit_key:
        logger.warning("找不到提交时间列，列名: %s", list(rows[0].keys()))
        return {}

    by_date: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        ts = str(row.get(submit_key) or "").strip()
        d = _parse_date(ts)
        if d and start_date <= d <= end_date:
            by_date[d].append(row)

    return by_date


# ──────────────────────────────────────────────
# 写入各日期目录的 Excel
# ──────────────────────────────────────────────

def write_date_export(date_str: str, qname: str, rows: list[dict]) -> Path:
    """将分组后的行写入 raw_exports/YYYY-MM-DD/{qname}.xlsx。"""
    from openpyxl import Workbook
    out_dir = RAW_EXPORT_DIR / date_str
    out_dir.mkdir(parents=True, exist_ok=True)

    safe_name = re.sub(r'[\\/:*?"<>|]', "_", qname)[:60]
    out_path = out_dir / f"{safe_name}.xlsx"

    wb = Workbook()
    ws = wb.active
    ws.title = "答卷数据"

    if rows:
        headers = list(rows[0].keys())
        ws.append(headers)
        for row in rows:
            ws.append([row.get(h, "") for h in headers])

    wb.save(out_path)
    logger.info("[%s] %s: 写入 %d 行 → %s", date_str, qname, len(rows), out_path)
    return out_path


# ──────────────────────────────────────────────
# 主流程
# ──────────────────────────────────────────────

def backfill(start_date: str, end_date: str) -> None:
    from playwright.sync_api import sync_playwright
    from wjx_data_tool.fetch_list import fetch_questionnaire_list
    from wjx_data_tool.excel_utils import read_rows as _rr

    if not STORAGE_STATE_FILE.exists():
        print("[错误] WJX storage state 不存在，请先运行: python -m wjx_data_tool.login")
        sys.exit(1)

    # Step 1: 确保今日快照存在（获取问卷ID列表）
    today = datetime.now().strftime("%Y-%m-%d")
    snapshot_file = SNAPSHOT_DIR / f"questionnaire_daily_snapshot_{today}.xlsx"
    if not snapshot_file.exists():
        print("[Step 1] 抓取问卷列表快照...")
        snapshot_file = fetch_questionnaire_list(snapshot_file)
    else:
        print(f"[Step 1] 使用已有快照: {snapshot_file}")

    snapshot_rows = _rr(snapshot_file)
    target_rows = [r for r in snapshot_rows if any(kw in str(r.get("问卷名称", "")) for kw in TARGET_QUESTIONNAIRE_KEYWORDS)]
    if not target_rows:
        print("[错误] 快照中找不到目标问卷，请检查 TARGET_QUESTIONNAIRE_KEYWORDS")
        sys.exit(1)

    print(f"[Step 1] 找到 {len(target_rows)} 个目标问卷: {[r.get('问卷名称') for r in target_rows]}")

    # Step 2: 下载全量 Excel
    tmp_dir = RAW_EXPORT_DIR / "_backfill_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    downloaded: list[tuple[str, Path]] = []  # (qname, file_path)
    session_expired = False

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=HEADLESS)
        context = browser.new_context(storage_state=str(STORAGE_STATE_FILE))
        try:
            page = context.new_page()
            for row in target_rows:
                qid = str(row.get("问卷ID", "")).strip()
                qname = str(row.get("问卷名称", "")).strip()
                if not qid:
                    logger.warning("跳过无ID问卷: %s", qname)
                    continue
                print(f"[Step 2] 下载全量: {qname} (ID={qid})")
                try:
                    out = _download_full_export(page, qid, qname, tmp_dir)
                    if out:
                        downloaded.append((qname, out))
                except RuntimeError as e:
                    if "SESSION_EXPIRED" in str(e):
                        session_expired = True
                        break
                    raise
        finally:
            context.close()
            browser.close()

    if session_expired:
        print("[错误] WJX Session 已过期，请先运行: python -m wjx_data_tool.login")
        shutil.rmtree(tmp_dir, ignore_errors=True)
        sys.exit(1)

    if not downloaded:
        print("[错误] 没有下载到任何文件")
        shutil.rmtree(tmp_dir, ignore_errors=True)
        sys.exit(1)

    # Step 3: 按日期分组写文件
    print(f"\n[Step 3] 按日期分组 ({start_date} ~ {end_date})...")
    dates_with_data: set[str] = set()

    for qname, file_path in downloaded:
        by_date = split_by_date(file_path, start_date, end_date)
        if not by_date:
            print(f"  [{qname}] 目标日期范围内无数据")
            continue
        for d, rows in sorted(by_date.items()):
            write_date_export(d, qname, rows)
            dates_with_data.add(d)
            print(f"  [{d}] {qname}: {len(rows)} 条")

    # Step 4: 对每个日期运行 merge_master
    if not dates_with_data:
        print("\n[完成] 目标日期范围内没有找到数据")
    else:
        print(f"\n[Step 4] 对 {len(dates_with_data)} 个日期运行 merge_master...")
        for d in sorted(dates_with_data):
            print(f"  合并 {d}...")
            try:
                merge_customer_master(date_str=d)
                print(f"  ✓ {d} 合并完成")
            except Exception as exc:
                print(f"  ✗ {d} 合并失败: {exc}")

    # 清理临时文件
    shutil.rmtree(tmp_dir, ignore_errors=True)
    print(f"\n[完成] 补录日期: {sorted(dates_with_data)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="WJX 历史数据补录")
    parser.add_argument("--start", default="2026-04-01", help="开始日期 YYYY-MM-DD")
    parser.add_argument("--end", default=(date.today() - timedelta(days=1)).strftime("%Y-%m-%d"), help="结束日期 YYYY-MM-DD（默认昨天）")
    args = parser.parse_args()

    print(f"补录范围: {args.start} ~ {args.end}")
    backfill(args.start, args.end)
