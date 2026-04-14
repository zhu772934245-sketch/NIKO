from __future__ import annotations

import argparse
import csv
import io
import os
import sys
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

from playwright.sync_api import Page, TimeoutError, sync_playwright


if hasattr(sys.stdout, "buffer"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "buffer"):
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")


BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
DATAREPORT_URL = "https://www.iwod.cn/admin/datareport?title=%E6%95%B0%E6%8D%AE%E6%8A%A5%E8%A1%A8"
USER_DATA_DIR = str(PROJECT_ROOT / "browser_data")
OUTPUT_DIR = BASE_DIR / "output"
TODAY = date.today().isoformat()
THIS_MONTH = TODAY[:7]

STORE_NAMES = [
    "LATTE拿铁私教健身",
    "LATTE 运动艺术空间",
]

COACH_NAME_MAP = {
    "amber-拿铁私教健身": "Amber",
    "amber": "Amber",
    "linda": "Linda",
    "latte-盟": "阿盟",
    "latte 前前": "前前",
    "小米cindy": "小米Cindy",
    "cacey": "Cacey",
}


def log(*args):
    print(*args, flush=True)


def parse_args():
    parser = argparse.ArgumentParser(description="抓取 IWOD 课时报表")
    parser.add_argument(
        "--period",
        choices=["today", "month"],
        default="month",
        help="抓取今日还是本月，默认本月",
    )
    return parser.parse_args()


def normalize_coach_name(name: str) -> str:
    coach = (name or "").strip()
    if not coach:
        return ""
    coach = coach.replace("(教练)", "").strip()
    compact = coach.lower()
    return COACH_NAME_MAP.get(compact, coach)


def wait_table_loaded(page: Page):
    page.wait_for_timeout(1200)
    try:
        page.get_by_label("课时报表").locator("table tbody tr").first.wait_for(timeout=15000)
    except TimeoutError:
        page.wait_for_timeout(3000)


def open_datareport(page: Page):
    page.goto(DATAREPORT_URL, wait_until="domcontentloaded", timeout=120000)
    page.wait_for_timeout(3000)
    page.locator("#card").get_by_text("课时报表", exact=True).click()
    wait_table_loaded(page)


def click_period(page: Page, period: str):
    label = "今日" if period == "today" else "本月"
    try:
        page.get_by_label("课时报表").get_by_text(label, exact=True).click()
        wait_table_loaded(page)
    except Exception as exc:
        log(f"[警告] 点击{label}失败: {exc}")


def click_search_if_present(page: Page):
    try:
        search_btn = page.get_by_role("button", name="搜索")
        if search_btn.count() > 0:
            search_btn.first.click()
            wait_table_loaded(page)
    except Exception:
        pass


def _current_store_text(page: Page) -> str:
    """读取当前门店选择框中显示的文字。"""
    try:
        return page.locator(".ant-select-selector:visible").first.inner_text(timeout=3000).strip()
    except Exception:
        return ""


def switch_store(page: Page, store_name: str, period: str, retry: int = 2):
    log(f"[切店] {store_name}")
    for attempt in range(1, retry + 2):
        try:
            store_select = page.locator(".ant-select-selector:visible").first
            store_select.click()
            page.wait_for_timeout(800)

            dropdown = page.locator(".ant-select-dropdown:not([style*='display: none'])").last
            option = dropdown.locator(".ant-select-item-option").filter(has_text=store_name).first
            if option.count() == 0:
                option = dropdown.locator("div").filter(has_text=store_name).first
            option.click(force=True)
            page.wait_for_timeout(1200)

            # 验证切换成功
            current = _current_store_text(page)
            if store_name in current or attempt > retry:
                break
            log(f"[重试 {attempt}] 切店后检测到 '{current}'，目标 '{store_name}'，重试…")
            page.wait_for_timeout(800)
        except Exception as exc:
            log(f"[警告] 切店异常 attempt={attempt}: {exc}")
            if attempt > retry:
                raise

    click_period(page, period)
    click_search_if_present(page)


def get_headers(page: Page) -> list[str]:
    headers = []
    header_cells = page.get_by_label("课时报表").locator("table thead th")
    for i in range(header_cells.count()):
        text = " ".join(header_cells.nth(i).inner_text().split())
        headers.append(text)
    return headers


def scrape_current_page_rows(page: Page, store_name: str) -> list[dict]:
    headers = get_headers(page)
    rows = []
    body_rows = page.get_by_label("课时报表").locator("table tbody tr")
    for i in range(body_rows.count()):
        row = body_rows.nth(i)
        cells = row.locator("td")
        values = []
        for j in range(cells.count()):
            values.append(" ".join(cells.nth(j).inner_text().split()))
        if not any(values):
            continue
        item = {"门店名称": store_name}
        for header, value in zip(headers, values):
            item[header] = value
        rows.append(item)
    return rows


def _report_scope(page: Page):
    return page.get_by_label("课时报表")


def _page_fingerprint(rows: list[dict]) -> tuple[str, ...]:
    if not rows:
        return ()
    first = rows[0]
    return tuple(str(first.get(key, "")) for key in sorted(first.keys()))


def _visible_pagination_next(page: Page):
    report = _report_scope(page)
    next_btn = report.locator(".ant-pagination .ant-pagination-next:visible").last
    if next_btn.count() == 0:
        next_btn = report.locator(".ant-pagination-next:visible").last
    return next_btn


def scrape_all_pages(page: Page, store_name: str) -> list[dict]:
    all_rows: list[dict] = []
    seen_pages: set[tuple[str, ...]] = set()

    while True:
        wait_table_loaded(page)
        current_rows = scrape_current_page_rows(page, store_name)
        fingerprint = _page_fingerprint(current_rows)
        if fingerprint and fingerprint in seen_pages:
            log(f"[警告] {store_name} 检测到重复页，停止翻页")
            break
        if fingerprint:
            seen_pages.add(fingerprint)
        all_rows.extend(current_rows)

        next_btn = _visible_pagination_next(page)
        if next_btn.count() == 0:
            break

        classes = next_btn.get_attribute("class") or ""
        if "ant-pagination-disabled" in classes:
            break

        next_btn.click(force=True)

        for _ in range(15):
            page.wait_for_timeout(400)
            wait_table_loaded(page)
            next_rows = scrape_current_page_rows(page, store_name)
            next_fingerprint = _page_fingerprint(next_rows)
            if next_fingerprint and next_fingerprint != fingerprint:
                break
        else:
            log(f"[警告] {store_name} 点击下一页后表格未变化，停止翻页")
            break

    return all_rows


def build_detail_rows(raw_rows: list[dict], period: str) -> list[dict]:
    details = []
    now_text = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    period_value = TODAY if period == "today" else THIS_MONTH
    for row in raw_rows:
        details.append(
            {
                "统计周期": period_value,
                "抓取时间": now_text,
                "门店名称": row.get("门店名称", ""),
                "教练": normalize_coach_name(row.get("教练", "")),
                "会员名": row.get("会员名", ""),
                "课程名称": row.get("课程名称", ""),
                "上课时间": row.get("上课时间", ""),
                "签到人数": row.get("签到人数", ""),
                "约课人手机号": row.get("约课人手机号", ""),
                "约课会员卡": row.get("约课会员卡", ""),
                "扣费（余额）": row.get("扣费（余额）", ""),
            }
        )
    return details


def build_summary_rows(detail_rows: list[dict], period: str) -> list[dict]:
    coach_stats: dict[tuple[str, str], dict[str, set | int]] = defaultdict(lambda: {"课时数": 0, "会员集合": set()})
    period_value = TODAY if period == "today" else THIS_MONTH

    for row in detail_rows:
        coach = row["教练"].strip()
        member_name = row["会员名"].strip()
        if not coach:
            continue

        key = (row["门店名称"], coach)
        coach_stats[key]["课时数"] += 1
        if member_name:
            coach_stats[key]["会员集合"].add(member_name)

    summary_rows = []
    for (store_name, coach), stats in sorted(
        coach_stats.items(),
        key=lambda x: (x[0][0], -int(x[1]["课时数"]), x[0][1]),
    ):
        summary_rows.append(
            {
                "统计周期": period_value,
                "门店名称": store_name,
                "教练": coach,
                "课时数": int(stats["课时数"]),
                "上课人数": len(stats["会员集合"]),
            }
        )
    return summary_rows


def write_csv(path: Path, rows: list[dict]):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8-sig")
        return

    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def main():
    args = parse_args()
    period_tag = "today" if args.period == "today" else "month"
    period_value = TODAY if args.period == "today" else THIS_MONTH

    OUTPUT_DIR.mkdir(exist_ok=True)
    detail_path = OUTPUT_DIR / f"sessions_detail_{period_tag}_{period_value}.csv"
    summary_path = OUTPUT_DIR / f"sessions_summary_{period_tag}_{period_value}.csv"

    all_raw_rows: list[dict] = []

    headless = os.environ.get("HEADLESS", "0") == "1"
    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=USER_DATA_DIR,
            headless=headless,
            args=["--no-sandbox", "--disable-dev-shm-usage"] if headless else [],
        )
        page = context.new_page()

        try:
            log("=" * 60)
            log(f"开始抓取 IWOD 课时报表: {'今日' if args.period == 'today' else '本月'}")
            log("=" * 60)
            open_datareport(page)

            for store_name in STORE_NAMES:
                switch_store(page, store_name, args.period)
                store_rows = scrape_all_pages(page, store_name)
                log(f"[完成] {store_name} 抓取 {len(store_rows)} 条课时记录")
                all_raw_rows.extend(store_rows)

        finally:
            context.close()

    detail_rows = build_detail_rows(all_raw_rows, args.period)
    summary_rows = build_summary_rows(detail_rows, args.period)

    write_csv(detail_path, detail_rows)
    write_csv(summary_path, summary_rows)

    log(f"[输出] 明细: {detail_path}")
    log(f"[输出] 汇总: {summary_path}")
    log(f"[总计] 课时明细 {len(detail_rows)} 条, 教练汇总 {len(summary_rows)} 条")


if __name__ == "__main__":
    main()
