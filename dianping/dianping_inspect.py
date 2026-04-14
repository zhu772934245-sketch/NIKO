"""
诊断脚本：检查大众点评页面实际 DOM 结构
输出：待回复元素的 class、标签、父级结构
"""
from __future__ import annotations
import json
from pathlib import Path
from playwright.sync_api import sync_playwright

DIANPING_URL = "https://g.dianping.com/dzim-main-pc/index.html#/"
STORAGE_STATE_FILE = Path(__file__).parent / "dianping_storage_state.json"

def inspect():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=True,
            args=["--disable-gpu", "--no-sandbox", "--disable-dev-shm-usage"],
        )
        context = browser.new_context(storage_state=str(STORAGE_STATE_FILE))
        page = context.new_page()
        page.goto(DIANPING_URL)
        page.wait_for_load_state("domcontentloaded")
        page.wait_for_timeout(5000)

        result = page.evaluate("""() => {
            const out = {};

            // 1. 找所有包含"待回复"文字的元素
            const allEls = document.querySelectorAll('*');
            const pending = [];
            for (const el of allEls) {
                if (el.childNodes.length === 1 &&
                    el.childNodes[0].nodeType === 3 &&
                    el.textContent.trim() === '待回复') {
                    // 找到包含"待回复"文字的最小元素，向上取3层
                    let p = el;
                    const chain = [];
                    for (let i = 0; i < 5; i++) {
                        if (!p) break;
                        chain.push({
                            tag: p.tagName,
                            class: p.className,
                            id: p.id,
                            text: p.textContent.trim().slice(0, 80),
                        });
                        p = p.parentElement;
                    }
                    pending.push(chain);
                }
            }
            out.pending_elements = pending.slice(0, 3);

            // 2. 左侧会话列表：找第一个会话项的结构
            const listItems = document.querySelectorAll('li, [class*="item"], [class*="contact"], [class*="session"]');
            const sample = [];
            for (const li of listItems) {
                if (li.textContent.includes('待回复') || li.textContent.includes('Noy') || li.textContent.includes('stv')) {
                    sample.push({
                        tag: li.tagName,
                        class: li.className,
                        id: li.id,
                        text: li.textContent.trim().slice(0, 100),
                    });
                    if (sample.length >= 3) break;
                }
            }
            out.list_items = sample;

            // 3. 输入框结构
            const inputs = document.querySelectorAll('textarea, [contenteditable], input[type=text]');
            out.inputs = Array.from(inputs).map(el => ({
                tag: el.tagName,
                class: el.className,
                contenteditable: el.contentEditable,
                placeholder: el.placeholder || '',
            })).slice(0, 5);

            // 4. 发送按钮
            const btns = Array.from(document.querySelectorAll('button, [class*="send"], [class*="btn"]'))
                .filter(el => el.textContent.includes('发送'));
            out.send_buttons = btns.map(el => ({
                tag: el.tagName,
                class: el.className,
                text: el.textContent.trim(),
            })).slice(0, 3);

            // 5. wujie-app iframe 内容
            const wujie = document.querySelector('wujie-app');
            if (wujie && wujie.shadowRoot) {
                const inner = wujie.shadowRoot.querySelector('body');
                out.wujie_body_text = inner ? inner.textContent.trim().slice(0, 200) : 'no body in shadowRoot';
            } else {
                out.wujie_info = 'no wujie-app or no shadowRoot';
            }

            return out;
        }""")

        print(json.dumps(result, ensure_ascii=False, indent=2))

        # 截图留存
        page.screenshot(path="screenshots/dianping_inspect.png", full_page=False)
        print("\n[截图] screenshots/dianping_inspect.png")

        context.close()
        browser.close()

if __name__ == "__main__":
    inspect()
