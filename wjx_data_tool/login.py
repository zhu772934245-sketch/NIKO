"""
问卷星登录助手
运行方式：python -m wjx_data_tool.login
或直接：  python wjx_data_tool/login.py

浏览器打开后手动登录，看到问卷列表后自动保存 session 并退出。

refresh_session()：不弹扫码，直接从持久化浏览器 profile 刷新 storage state。
如果持久化 profile 的 session 还有效，刷新成功；否则返回 False（需重新扫码登录）。
"""
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

from .config import BROWSER_DATA_DIR, STORAGE_STATE_FILE

WJX_HOME = "https://www.wjx.cn/newwjx/manage/myquestionnaires.aspx"


def is_logged_in(page) -> bool:
    try:
        body = page.locator("body").inner_text(timeout=5000)
        if "未登录" in body or "请先登录" in body:
            return False
        logged_in_signals = ["新建问卷", "我的问卷", "答卷", "编辑", "分析", "发布"]
        return any(s in body for s in logged_in_signals)
    except Exception:
        return False


def refresh_session(silent: bool = False) -> bool:
    """
    用持久化浏览器 profile (BROWSER_DATA_DIR) 静默刷新 storage state。
    不弹扫码窗口，适合定时任务或在过期后自动重试。
    返回 True 表示刷新成功，False 表示 profile 也过期了（需手动扫码）。
    """
    if not BROWSER_DATA_DIR.exists():
        if not silent:
            print("持久化 profile 不存在，请先运行 login 完成首次扫码。")
        return False

    if not silent:
        print("尝试从持久化 profile 刷新 session（无需扫码）……")

    try:
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                user_data_dir=str(BROWSER_DATA_DIR),
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage"],
            )
            page = ctx.new_page()
            page.goto(WJX_HOME, timeout=30000)
            page.wait_for_load_state("networkidle", timeout=15000)
            page.wait_for_timeout(2000)

            if not is_logged_in(page):
                ctx.close()
                if not silent:
                    print("持久化 profile 的 session 已过期，需重新扫码登录。")
                return False

            ctx.storage_state(path=str(STORAGE_STATE_FILE))
            ctx.close()

        if not silent:
            print(f"Session 已刷新 → {STORAGE_STATE_FILE}")
        return True

    except Exception as e:
        if not silent:
            print(f"刷新失败: {e}")
        return False


def main():
    print(f"browser_data 目录: {BROWSER_DATA_DIR}")

    # 先尝试无扫码刷新
    if refresh_session():
        print("Session 刷新成功，无需扫码！")
        print("可直接运行：python -m wjx_data_tool.main")
        return

    # 刷新失败 → 打开浏览器让用户扫码
    print("需要扫码登录，浏览器正在打开……")

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=str(BROWSER_DATA_DIR),
            headless=False,
            args=["--start-maximized"],
            no_viewport=True,
        )
        page = ctx.new_page()
        page.goto(WJX_HOME)

        print("等待登录完成（最多 3 分钟）……")
        deadline = time.time() + 180
        while time.time() < deadline:
            if is_logged_in(page):
                print("检测到登录成功！")
                break
            time.sleep(3)
        else:
            print("等待超时（3 分钟内未检测到登录），请重新运行。")
            ctx.close()
            return

        page.wait_for_timeout(2000)
        ctx.storage_state(path=str(STORAGE_STATE_FILE))
        print(f"Storage state 已保存到: {STORAGE_STATE_FILE}")
        ctx.close()

    print("Session 已保存，以后可直接跑：python -m wjx_data_tool.main")


if __name__ == "__main__":
    main()
