"""
本地测试脚本：对 test_dianping_mock.html 运行自动回复逻辑
不需要登录，不访问真实大众点评
运行: python test_dianping_bot.py
"""
from __future__ import annotations
import io, json, re, sys, time
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

from playwright.sync_api import sync_playwright

MOCK_URL = f"file:///{Path('test_dianping_mock.html').resolve().as_posix()}"
TODAY_TIME_RE = re.compile(r"^\d{1,2}:\d{2}")
STORE_WECHAT = {
    "阳光": "15399977999", "私教健身": "15399977999",
    "学士": "15367870631", "运动艺术": "15367870631",
}
EXCLUDE_NAMES = {"接待助手", "系统消息"}
_replied: set[str] = set()


def _sr(page, js):
    return page.evaluate(f"""() => {{
        const root = document.querySelector("wujie-app")?.shadowRoot;
        if (!root) return null;
        {js}
    }}""")


def get_pending(page):
    result = _sr(page, """
        const items = root.querySelectorAll(".chat-list-item");
        const pending = [];
        items.forEach(item => {
            const name = item.querySelector(".userinfo-username")?.textContent.trim() || "";
            if (!name) return;
            const hasPendingTag = !!item.querySelector(".operation-info-tags");
            const badgeEl = item.querySelector(".mtd-badge-text");
            const badgeHidden = badgeEl?.className?.includes("hidden");
            const badgeCount = parseInt(badgeEl?.textContent?.trim() || "0");
            const hasUnread = !badgeHidden && badgeCount > 0;
            const lastPreview = item.querySelector(".userinfo-lastchat")?.textContent.trim() || "";
            const chattime = item.querySelector(".userinfo-chattime")?.textContent.trim() || "";
            if (hasPendingTag || hasUnread) {
                pending.push({ name, lastPreview, chattime, hasPendingTag, hasUnread });
            }
        });
        return pending;
    """)
    items = result or []
    filtered = []
    for c in items:
        if c["name"] in EXCLUDE_NAMES:
            continue
        if not TODAY_TIME_RE.match(c.get("chattime", "")):
            print(f"  [跳过] {c['name']} 时间={c.get('chattime')}（非今日）")
            continue
        filtered.append(c)
    return filtered


def click_conv(page, name):
    ok = _sr(page, f"""
        for (const item of root.querySelectorAll(".chat-list-item")) {{
            if (item.querySelector(".userinfo-username")?.textContent.trim() === "{name}") {{
                item.click(); return true;
            }}
        }}
        return false;
    """)
    if ok: page.wait_for_timeout(800)
    return bool(ok)


def get_store(page):
    return _sr(page, """
        const el = root.querySelector(".user-center-info-base");
        return el ? el.textContent.trim() : "";
    """) or ""


def get_last_customer_msg(page):
    return _sr(page, """
        const containers = Array.from(root.querySelectorAll(".message-container"));
        for (let i = containers.length - 1; i >= 0; i--) {
            const c = containers[i];
            if (c.querySelector(".message-recall-area")) continue;
            const textEl = c.querySelector(".text-message");
            let text = (textEl?.textContent || c.textContent).trim();
            text = text.replace(/已读|未读/g, "").trim();
            if (text && text.length > 0) return text;
        }
        return "你好";
    """) or "你好"


def send_reply(page, text):
    filled = _sr(page, f"""
        const pre = root.querySelector("pre.dzim-chat-input-container");
        if (!pre) return false;
        pre.focus();
        document.execCommand("selectAll");
        document.execCommand("delete");
        document.execCommand("insertText", false, {json.dumps(text)});
        return true;
    """)
    if not filled:
        return False
    page.wait_for_timeout(300)
    clicked = _sr(page, """
        const btn = root.querySelector(".dzim-chat-input-send button");
        if (btn) { btn.click(); return true; }
        return false;
    """)
    page.wait_for_timeout(500)
    return bool(clicked)


def detect_wechat(store_text):
    for kw, wechat in STORE_WECHAT.items():
        if kw in store_text:
            return wechat
    return "15399977999"


def mock_reply(customer_msg, store_hint, wechat):
    """不调用真实 Qwen，直接返回模拟回复"""
    return f"您好～感谢关注！{store_hint[:10] or 'LATTE健身'} 期待您来体验\n加店长微信 {wechat} 预约体验哦～"


# ─── 主流程 ──────────────────────────────────────────────
print("=" * 55)
print("  大众点评自动回复 - 本地 Mock 测试")
print("=" * 55)
print(f"  页面: {MOCK_URL}")
print(f"  规则: 只处理今天 HH:MM 格式的消息，跳过 X月X日 旧消息")
print("=" * 55)

with sync_playwright() as pw:
    browser = pw.chromium.launch(headless=False)   # 本地测试用有头模式
    page = browser.new_page()
    page.goto(MOCK_URL)
    page.wait_for_load_state("domcontentloaded")
    page.wait_for_timeout(2000)

    # 等待 shadow root 就绪
    for _ in range(10):
        ready = page.evaluate("""() => {
            const sr = document.querySelector("wujie-app")?.shadowRoot;
            return sr && sr.querySelectorAll(".chat-list-item").length > 0;
        }""")
        if ready: break
        time.sleep(1)

    print("\n[就绪] 页面加载完成，开始扫描...\n")

    for round_num in range(1, 4):
        print(f"──── 第 {round_num} 轮扫描 ────────────────────────")
        candidates = get_pending(page)

        new_ones = [c for c in candidates if f"{c['name']}|{c['lastPreview']}" not in _replied]

        if new_ones:
            print(f"[发现] {len(new_ones)} 个需回复: {[c['name'] for c in new_ones]}")
        else:
            print("[结果] 无新消息需要回复")

        for conv in new_ones:
            uid = conv["name"]
            key = f"{uid}|{conv['lastPreview']}"
            print(f"\n  → 处理: {uid}  chattime={conv['chattime']}  preview={conv['lastPreview'][:20]}")

            if not click_conv(page, uid):
                print("    [失败] 点击会话失败")
                continue

            store = get_store(page)
            wechat = detect_wechat(store)
            last_msg = get_last_customer_msg(page)

            print(f"    店铺: {store[:50]}")
            print(f"    微信: {wechat}")
            print(f"    客户: {last_msg[:50]}")

            reply = mock_reply(last_msg, store, wechat)
            print(f"    回复: {reply[:60]}")

            if send_reply(page, reply):
                _replied.add(key)
                print(f"    [✓] 发送成功")
            else:
                print(f"    [✗] 发送失败")

            time.sleep(1)

        if round_num < 3:
            print(f"\n[等待] 5秒后进行第 {round_num+1} 轮...")
            print("      （可点击页面上的「模拟新消息」按钮测试新消息检测）")
            time.sleep(5)

    print("\n" + "=" * 55)
    print("测试完成。浏览器保持打开，可继续手动测试。")
    print("关闭浏览器窗口即可退出。")
    print("=" * 55)

    try:
        page.wait_for_event("close", timeout=120000)
    except Exception:
        pass
    browser.close()
