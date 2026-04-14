"""
大众点评登录工具
首次运行时用此脚本完成登录，保存 session 到 dianping_storage_state.json
之后 dianping_autoreply.py 会自动复用登录态。

运行方式: python dianping_login.py
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

DIANPING_URL = "https://g.dianping.com/dzim-main-pc/index.html#/"
STORAGE_STATE_FILE = Path(__file__).parent / "dianping_storage_state.json"
BROWSER_DATA_DIR = Path(__file__).parent / "browser_data_dianping"


def login():
    BROWSER_DATA_DIR.mkdir(parents=True, exist_ok=True)
    print("=" * 50)
    print("大众点评 登录工具")
    print("=" * 50)
    print("浏览器将自动打开，请手动完成扫码/登录。")
    print("登录成功后程序自动保存 session，窗口会自动关闭。")
    print()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()
        page.goto(DIANPING_URL)
        print(f"[浏览器] 已打开 {DIANPING_URL}")
        print("[等待] 请在浏览器中完成登录（最多等待 3 分钟）...")

        for i in range(60):
            try:
                body = page.locator("body").inner_text(timeout=3000)
                if any(kw in body for kw in ["待回复", "全部门店", "店铺数据", "消息列表"]):
                    print(f"\n[成功] 检测到登录成功！")
                    break
            except Exception:
                pass
            print(f"\r  等待中... {(i+1)*3}s", end="", flush=True)
            time.sleep(3)
        else:
            print("\n[超时] 未检测到登录成功，请重试。")
            context.close()
            browser.close()
            return

        # 保存 storage state
        state = context.storage_state()
        STORAGE_STATE_FILE.write_text(json.dumps(state), encoding="utf-8")
        print(f"[保存] 登录态已保存 → {STORAGE_STATE_FILE}")
        print("[完成] 现在可以运行 dianping_autoreply.py 开始自动回复。")

        page.wait_for_timeout(2000)
        context.close()
        browser.close()


if __name__ == "__main__":
    login()
