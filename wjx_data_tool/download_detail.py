from __future__ import annotations

import re
import time
import urllib.parse
from datetime import datetime
from pathlib import Path

import requests as http_requests
from playwright.sync_api import Page, sync_playwright

from .config import (
    BROWSER_DATA_DIR, HEADLESS, RAW_EXPORT_DIR, SNAPSHOT_DIR,
    STORAGE_STATE_FILE, TARGET_QUESTIONNAIRE_KEYWORDS, WJX_LIST_URL,
)
from .excel_utils import read_rows
from .logger import get_logger


def _ensure_session() -> None:
    """Session 不存在或过期时，尝试从持久化 profile 静默刷新。"""
    if not STORAGE_STATE_FILE.exists():
        logger.info("storage state 不存在，尝试从持久化 profile 刷新……")
        from .login import refresh_session
        refresh_session(silent=False)


logger = get_logger("wjx_download_detail")

WJX_BASE = "https://www.wjx.cn"


def _matches_target(name: str) -> bool:
    return any(kw in name for kw in TARGET_QUESTIONNAIRE_KEYWORDS)


def _snapshot_file(date_str: str | None = None) -> Path:
    date_str = date_str or datetime.now().strftime("%Y-%m-%d")
    return SNAPSHOT_DIR / f"questionnaire_daily_snapshot_{date_str}.xlsx"


def _output_dir(date_str: str | None = None) -> Path:
    date_str = date_str or datetime.now().strftime("%Y-%m-%d")
    out = RAW_EXPORT_DIR / date_str
    out.mkdir(parents=True, exist_ok=True)
    return out


def _safe_filename(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|]', "_", name)
    return name[:60]


def _click_today_tab(page: Page, activity_id: str) -> None:
    """点击"当日" tab，只显示当天新增的答卷。"""
    try:
        # 当日 tab 的 href 包含 ec=1月X日-1日 之类的参数
        today_link = page.locator(f'a[href*="activity={activity_id}"][href*="ec="]').first
        if today_link.count() == 0:
            # 直接按文字匹配
            today_link = page.get_by_text("当日", exact=True).first
        today_link.wait_for(state="visible", timeout=5000)
        today_link.click()
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(1500)
        logger.info("已切换到当日视图")
    except Exception as exc:
        logger.warning("点击当日 tab 失败，将下载全量数据: %s", exc)


def _get_oss_download_url(page: Page, activity_id: str) -> str | None:
    """
    拦截 AJAX 响应拿到 OSS 签名下载链接。
    流程：
      1. JS 全选所有行
      2. 点"下载答卷数据" → 点"按文本下载Excel"
      3. 拦截 ?dw=1&dt=0&ajax=1 的响应，取第一段 URL（§ 分隔）
    """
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
        page.wait_for_timeout(3000)

    except Exception as exc:
        logger.error("触发下载失败 [%s]: %s", activity_id, exc)
    finally:
        page.remove_listener("response", on_response)

    return oss_url


def _download_one(page: Page, activity_id: str, name: str, output_dir: Path, date_str: str) -> Path | None:
    try:
        url = f"{WJX_BASE}/wjx/activitystat/viewstatsummary.aspx?activity={activity_id}&sat=1"
        logger.info("进入下载页 [%s]: %s", name, url)
        page.goto(url)
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(2000)

        body = page.locator("body").inner_text(timeout=5000)
        if "未登录" in body or "请先登录" in body:
            raise RuntimeError("SESSION_EXPIRED")
        if "页面不存在" in body:
            logger.warning("页面不存在: %s", url)
            return None

        # 点"当日" tab 只看当天新增
        _click_today_tab(page, activity_id)

        oss_url = _get_oss_download_url(page, activity_id)
        if not oss_url:
            logger.warning("未获取到下载链接: %s", name)
            return None

        # 从 OSS URL 提取文件名
        parsed = urllib.parse.urlparse(oss_url)
        raw_fname = urllib.parse.unquote(parsed.path.split("/")[-1])
        safe_name = _safe_filename(name or activity_id)
        ext = Path(raw_fname).suffix or ".xlsx"
        save_path = output_dir / f"{safe_name}{ext}"

        resp = http_requests.get(oss_url, timeout=60)
        resp.raise_for_status()
        save_path.write_bytes(resp.content)
        logger.info("已保存: %s (%d bytes)", save_path, len(resp.content))
        return save_path

    except Exception as exc:
        logger.error("下载失败 [%s]: %s", name, exc)
        return None


def _do_download(playwright, rows: list[dict], output_dir: Path, date_str: str) -> list[Path]:
    """使用 storage state 执行实际下载。"""
    browser = playwright.chromium.launch(headless=HEADLESS)
    context = browser.new_context(
        storage_state=str(STORAGE_STATE_FILE),
        accept_downloads=True,
    )
    saved: list[Path] = []
    try:
        page = context.new_page()
        for row in rows:
            qid = str(row.get("问卷ID") or "")
            qname = str(row.get("问卷名称") or "")
            if not qid:
                logger.warning("问卷 ID 为空，跳过: %s", qname)
                continue
            result = _download_one(page, qid, qname, output_dir, date_str)
            if result:
                saved.append(result)
            time.sleep(1)
    finally:
        context.close()
        browser.close()
    return saved


def download_questionnaire_details(date_str: str | None = None) -> list[Path]:
    """
    从今日快照中筛选目标问卷，下载当日新增答卷 Excel。
    目标关键词: TARGET_KEYWORDS
    """
    date_str = date_str or datetime.now().strftime("%Y-%m-%d")
    snapshot_file = _snapshot_file(date_str)
    all_rows = read_rows(snapshot_file)
    if not all_rows:
        raise FileNotFoundError(f"今日快照不存在或为空: {snapshot_file}")

    rows = [r for r in all_rows if _matches_target(str(r.get("问卷名称") or ""))]
    if not rows:
        logger.warning("快照中没有匹配 %s 的问卷", TARGET_QUESTIONNAIRE_KEYWORDS)
        return []

    logger.info("目标问卷 %d 个: %s", len(rows), [r.get("问卷名称") for r in rows])
    _ensure_session()
    output_dir = _output_dir(date_str)

    session_expired = False
    with sync_playwright() as playwright:
        try:
            saved = _do_download(playwright, rows, output_dir, date_str)
        except RuntimeError as e:
            if "SESSION_EXPIRED" not in str(e):
                raise
            logger.warning("下载中检测到 Session 过期，退出当前 playwright 后刷新……")
            session_expired = True
            saved = []

    # 必须先退出 sync_playwright() 上下文，才能在 refresh_session 中再次打开
    if session_expired:
        from .login import refresh_session
        if not refresh_session(silent=False):
            raise RuntimeError(
                "Session 已过期且自动刷新失败。\n"
                "请手动运行：python -m wjx_data_tool.login"
            )
        logger.info("Session 刷新成功，重新下载……")
        with sync_playwright() as playwright:
            saved = _do_download(playwright, rows, output_dir, date_str)

    logger.info("下载完成，共保存 %d 个文件", len(saved))
    return saved
