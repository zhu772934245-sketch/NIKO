from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

from .config import BROWSER_DATA_DIR, HEADLESS, SNAPSHOT_DIR, SNAPSHOT_HEADERS, STORAGE_STATE_FILE, WJX_LIST_URL
from .excel_utils import overwrite_rows
from .logger import get_logger


def _ensure_session() -> bool:
    """
    确保 storage state 有效。如果已过期，尝试从持久化 profile 静默刷新。
    返回 True 表示可以继续，False 表示需要手动扫码。
    """
    from .login import refresh_session
    if not STORAGE_STATE_FILE.exists():
        logger.info("storage state 不存在，尝试从持久化 profile 刷新……")
        return refresh_session(silent=False)
    return True


logger = get_logger("wjx_fetch_list")

WJX_BASE = "https://www.wjx.cn"


@dataclass
class QuestionnaireSnapshot:
    日期: str
    问卷名称: str
    问卷ID: str
    当前答卷总数: int
    状态: str
    页面更新时间: str
    抓取时间: str


def _collect_snapshots(page: Page) -> list[QuestionnaireSnapshot]:
    """
    提取问卷列表。
    DOM 结构：
      dl.survey-items > dt.item-top
        a.item-tit[title="问卷名"]
        div.item-id  → "ID:316242081"
        a[href*="reporttransfer"] → 纯数字答卷数
        div.item-runing / span  → 状态
        div.item-date / ...     → 更新时间
    """
    now = datetime.now()
    snapshots: list[QuestionnaireSnapshot] = []

    # JS 直接提取，避免编码问题
    JS = """
    () => {
        const items = [];
        document.querySelectorAll('dl.survey-items').forEach(dl => {
            const titleEl = dl.querySelector('a.item-tit');
            const idEl    = dl.querySelector('div.item-id, .item-id');
            const cntEl   = dl.querySelector('a[href*="reporttransfer"]');

            const name    = titleEl ? (titleEl.getAttribute('title') || titleEl.innerText).trim() : '';
            const idRaw   = idEl ? idEl.innerText.trim() : '';
            const idMatch = idRaw.match(/\\d{6,}/);
            const qid     = idMatch ? idMatch[0] : '';
            const count   = cntEl ? parseInt(cntEl.innerText.trim()) || 0 : 0;

            const text = dl.innerText;
            let status = '';
            for (const s of ['已发布','已结束','未发布','草稿','进行中','收集中']) {
                if (text.includes(s)) { status = s; break; }
            }

            const dateM = text.match(/\\d{4}\\/\\d{1,2}\\/\\d{1,2}/);
            const updated = dateM ? dateM[0] : '';

            if (name || qid) items.push({name, qid, count, status, updated});
        });
        return items;
    }
    """
    raw = page.evaluate(JS)

    now_str = now.strftime("%Y-%m-%d")
    now_full = now.strftime("%Y-%m-%d %H:%M:%S")
    for item in raw:
        if not item.get("name") and not item.get("qid"):
            continue
        snapshots.append(QuestionnaireSnapshot(
            日期=now_str,
            问卷名称=item["name"],
            问卷ID=item["qid"],
            当前答卷总数=item["count"],
            状态=item["status"],
            页面更新时间=item["updated"],
            抓取时间=now_full,
        ))

    if not snapshots:
        body_text = page.locator("body").inner_text()
        raise RuntimeError(f"未从列表页提取到问卷数据。页面片段:\n{body_text[:500]}")

    return snapshots


def _fetch_with_context(playwright, output_path: Path) -> Path:
    """实际抓取逻辑，使用 storage state 运行。"""
    browser = playwright.chromium.launch(headless=HEADLESS)
    context = browser.new_context(storage_state=str(STORAGE_STATE_FILE))
    try:
        page = context.new_page()
        page.goto(WJX_LIST_URL)
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(3000)

        body_text = page.locator("body").inner_text()
        if "未登录" in body_text or "请先登录" in body_text:
            raise RuntimeError("SESSION_EXPIRED")

        snapshots = _collect_snapshots(page)
        rows = [[asdict(s)[h] for h in SNAPSHOT_HEADERS] for s in snapshots]
        overwrite_rows(output_path, SNAPSHOT_HEADERS, rows, sheet_name="每日快照")
        logger.info("快照写入完成: %s, 共 %d 条", output_path, len(rows))
        return output_path
    finally:
        context.close()
        browser.close()


def fetch_questionnaire_list(output_path: Path | None = None) -> Path:
    if output_path is None:
        output_path = SNAPSHOT_DIR / f"questionnaire_daily_snapshot_{datetime.now().strftime('%Y-%m-%d')}.xlsx"

    _ensure_session()
    logger.info("打开问卷列表页: %s", WJX_LIST_URL)

    session_expired = False
    with sync_playwright() as playwright:
        try:
            return _fetch_with_context(playwright, output_path)
        except RuntimeError as e:
            if "SESSION_EXPIRED" not in str(e):
                raise
            logger.warning("Session 已过期，退出当前 playwright 后刷新……")
            session_expired = True

    # 必须先退出 sync_playwright() 上下文，才能在 refresh_session 中再次打开
    if session_expired:
        from .login import refresh_session
        if not refresh_session(silent=False):
            raise RuntimeError(
                "Session 已过期且自动刷新失败。\n"
                "请手动运行：python -m wjx_data_tool.login"
            )
        logger.info("Session 刷新成功，重新抓取……")
        with sync_playwright() as playwright:
            return _fetch_with_context(playwright, output_path)
