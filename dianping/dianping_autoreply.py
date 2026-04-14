"""
大众点评商家后台自动回复机器人
- 监控"待回复"会话，调用本地 Qwen 生成自然回复
- 按店铺自动附加对应店长威信
- 运行方式: python dianping_autoreply.py
"""
from __future__ import annotations

import io
import json
import logging
import os
import re
import sys
import time
from pathlib import Path

# 强制控制台输出 UTF-8
if hasattr(sys.stdout, "buffer"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "buffer"):
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

# 日志：同时输出到控制台和 UTF-8 文件
_log_file = Path(__file__).parent / "logs" / "dianping_autoreply.log"
_log_file.parent.mkdir(exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(_log_file, encoding="utf-8"),
    ],
)
log = logging.getLogger("dp")


def _p(*args):
    """print wrapper，同时写日志文件。"""
    msg = " ".join(str(a) for a in args)
    log.info(msg)

import requests
from playwright.sync_api import Page, sync_playwright

# ──────────────────────────────────────────────
# 配置
# ──────────────────────────────────────────────

DIANPING_URL = "https://g.dianping.com/dzim-main-pc/index.html#/"
STORAGE_STATE_FILE = Path(__file__).parent / "dianping_storage_state.json"

OLLAMA_URL = "http://127.0.0.1:11434/api/generate"
MODEL_NAME = "qwen3:30b-a3b"

STORE_WECHAT = {
    "阳光": "15399977999",
    "私教健身": "15399977999",
    "学士": "15367870631",
    "运动艺术": "15367870631",
}

HEADLESS = False
POLL_INTERVAL = 5  # 秒

_replied: set[str] = set()

# 文件锁：防止多实例同时运行
_LOCK_FILE = Path(__file__).parent / "dianping_autoreply.lock"


def _acquire_lock():
    if _LOCK_FILE.exists():
        try:
            old_pid = int(_LOCK_FILE.read_text().strip())
            # 检查旧进程是否还活着
            import psutil
            if psutil.pid_exists(old_pid):
                _p(f"[错误] 已有实例在运行 (PID {old_pid})，退出。")
                sys.exit(1)
        except Exception:
            pass  # 旧锁文件无效，覆盖
    _LOCK_FILE.write_text(str(os.getpid()))


def _release_lock():
    try:
        _LOCK_FILE.unlink(missing_ok=True)
    except Exception:
        pass


# 简单问候关键词 → 秒回模板，不调用 Qwen
_SIMPLE_GREETINGS = re.compile(
    r"^(你好|您好|在吗|在么|有人吗|有人么|hello|hi|哈喽|嗨|喂|请问|咨询一下|[？?。！!～~]*)\s*$",
    re.IGNORECASE,
)


# ──────────────────────────────────────────────
# Shadow DOM 工具
# ──────────────────────────────────────────────

def _sr(page: Page, js: str):
    """在 wujie-app shadow root 里执行 JS。"""
    return page.evaluate(f"""() => {{
        const root = document.querySelector("wujie-app")?.shadowRoot;
        if (!root) return null;
        {js}
    }}""")


# ──────────────────────────────────────────────
# Qwen 回复生成
# ──────────────────────────────────────────────

SYSTEM_PROMPT = """/no_think
你是 LATTE 健身的客服，说话自然亲切，像真人一样，不要有机器人感。

门店介绍：
- LATTE拿铁私教健身馆（阳光店）：位于长沙阳光100附近，专注1V1私教，环境精致、器械专业，私教均持有国家认证资格证书，擅长塑形、减脂、增肌
- LATTE拿铁运动艺术空间（学士店）：位于长沙学士路，提供1V1私教课和多种团课（瑜伽、普拉提、搏击操等），空间宽敞、氛围活跃

课程：
- 私教课：一对一定制训练计划，针对个人目标（减脂/增肌/塑形/康复）
- 团课：多种课程可选，适合喜欢集体氛围的学员
- 体验课：可到店体验，价格加威信咨询

教练：
- 全部持国家职业资格认证（NSCA/NASM等），有丰富带课经验
- 有男女教练可选，可根据需求安排

规则：
1. 回答客户问题（课程、价格、地址、教练等）要自然简短
2. 不直接报价，说"加威信给你发最新优惠"
3. 引导加威信预约体验课（体验课不免费，不要说免费）
4. 结尾引导加威信（威信号由系统自动附加，你不用写）
5. 回复2-3句话，不要啰嗦
6. 只输出回复内容本身，不要任何前缀或解释"""


def _ask_qwen(customer_message: str, store_hint: str = "") -> str:
    # 简单问候直接返回空，走模板秒回，不调用 Qwen
    if _SIMPLE_GREETINGS.match(customer_message.strip()):
        _p("  [快速] 简单问候，跳过 Qwen 直接模板回复")
        return ""
    store_ctx = f"当前门店：{store_hint}\n" if store_hint else ""
    prompt = f"{SYSTEM_PROMPT}\n\n{store_ctx}客户说：{customer_message}\n\n回复："
    try:
        resp = requests.post(
            OLLAMA_URL,
            json={"model": MODEL_NAME, "prompt": prompt, "stream": False,
                  "options": {"num_predict": 120, "num_ctx": 512}},
            timeout=60,
        )
        resp.raise_for_status()
        text = resp.json().get("response", "").strip()
        # 去掉 Qwen3 思考块
        text = re.sub(r"<think>[\s\S]*?</think>", "", text).strip()
        # 去掉 Qwen 可能自行写出的手机号，避免混淆店铺
        text = re.sub(r"1[3-9]\d{9}", "", text).strip()
        return text
    except Exception as exc:
        _p(f"  [Qwen] 调用失败: {exc}")
        return ""


def _build_reply(qwen_text: str, wechat: str) -> str:
    if not qwen_text:
        text = f"您好！感谢关注～加店长威信 {wechat} 预约体验课哦"
    else:
        text = f"{qwen_text}\n加店长威信 {wechat} 预约体验哦～"
    # 把所有"威信"替换为"威信"，避免平台屏蔽
    return text.replace("威信", "威信")


def _detect_wechat(store_text: str) -> str:
    for kw, wechat in STORE_WECHAT.items():
        if kw in store_text:
            return wechat
    return "15399977999"


# ──────────────────────────────────────────────
# 页面操作（全部走 shadow root JS）
# ──────────────────────────────────────────────

EXCLUDE_NAMES = {"接待助手", "系统消息", "大众点评小助手"}  # 系统账号，不回复

# 今天的消息时间格式：HH:MM 或 HH:MM:SS（无日期）
# 旧消息格式：X月X日 或 昨天 等
_TODAY_TIME_RE = re.compile(r"^\d{1,2}:\d{2}")


def _get_pending_conversations(page: Page) -> list[dict]:
    """
    返回需要回复的会话，同时满足：
      1. 有"待回复"标签 OR 未读角标 > 0
      2. 列表时间是今天格式（HH:MM），排除历史旧消息
    每项返回 {name, lastPreview, chattime}
    """
    result = _sr(page, """
        const items = root.querySelectorAll(".chat-list-item");
        const pending = [];
        items.forEach(item => {
            const nameEl = item.querySelector(".userinfo-username");
            const name = nameEl ? nameEl.textContent.trim() : "";
            if (!name) return;

            const tags = item.querySelector(".operation-info-tags");
            const hasPendingTag = tags && tags.textContent.includes("待回复");

            const badgeEl = item.querySelector(".mtd-badge-text");
            const badgeClass = badgeEl ? (badgeEl.className || "") : "";
            const badgeCount = parseInt((badgeEl ? badgeEl.textContent.trim() : "") || "0");
            const hasUnreadBadge = !badgeClass.includes("hidden") && badgeCount > 0;

            const lastMsgEl = item.querySelector(".userinfo-lastchat");
            const lastPreview = lastMsgEl ? lastMsgEl.textContent.trim() : "";

            // 会话列表右上角时间：今天消息显示 HH:MM，旧消息显示 X月X日
            const timeEl = item.querySelector(".userinfo-chattime");
            const chattime = timeEl ? timeEl.textContent.trim() : "";

            if (hasPendingTag || hasUnreadBadge) {
                pending.push({ name, lastPreview, chattime, hasPendingTag, hasUnreadBadge });
            }
        });
        return pending;
    """)
    items = result or []
    if items:
        _p(f"  [DOM] 找到 {len(items)} 个待处理项: " +
           ", ".join(f"{c['name']}(time={c.get('chattime')},tag={c.get('hasPendingTag')},badge={c.get('hasUnreadBadge')})" for c in items))
    filtered = []
    for c in items:
        if c["name"] in EXCLUDE_NAMES:
            _p(f"  [跳过] {c['name']} 系统账号")
            continue
        # 只处理今天的消息（时间格式 HH:MM），跳过历史旧消息
        if not _TODAY_TIME_RE.match(c.get("chattime", "")):
            _p(f"  [跳过] {c['name']} 最后消息时间={c.get('chattime')}（非今日，忽略）")
            continue
        filtered.append(c)
    return filtered


def _click_conversation(page: Page, uid: str) -> bool:
    """点击指定用户名的会话。"""
    clicked = _sr(page, f"""
        const items = root.querySelectorAll(".chat-list-item");
        for (const item of items) {{
            const nameEl = item.querySelector(".userinfo-username");
            if (nameEl && nameEl.textContent.trim() === "{uid}") {{
                item.click();
                return true;
            }}
        }}
        return false;
    """)
    if clicked:
        page.wait_for_timeout(1800)
    return bool(clicked)


def _get_store_info(page: Page) -> str:
    """从当前打开的会话头部获取店铺来源文字。"""
    result = _sr(page, """
        // 精确选择器：user-center-info-base 包含完整来源文字
        const el = root.querySelector(".user-center-info-base");
        if (el) return el.textContent.trim();
        // 备用
        const el2 = root.querySelector(".user-center-info");
        if (el2) return el2.textContent.trim();
        return "";
    """)
    return result or ""


def _is_last_message_from_staff(page: Page) -> bool:
    """检查最后一条消息是否是工作人员发出的（管理员消息有 .message-recall-area）。"""
    result = _sr(page, """
        const containers = Array.from(root.querySelectorAll(".message-container"));
        for (let i = containers.length - 1; i >= 0; i--) {
            const c = containers[i];
            // 跳过纯时间戳节点
            const textEl = c.querySelector(".text-message");
            const text = (textEl ? textEl.textContent : c.textContent).replace(/已读|未读/g, "").trim();
            if (!text || text.length === 0) continue;
            return !!c.querySelector(".message-recall-area");
        }
        return false;
    """)
    return bool(result)


def _get_last_customer_message(page: Page) -> str:
    """获取最后一条客户消息（非管理员发出的）。"""
    result = _sr(page, """
        const containers = Array.from(root.querySelectorAll(".message-container"));
        // 管理员消息有 .message-recall-area（可撤回），客户消息没有
        for (let i = containers.length - 1; i >= 0; i--) {
            const c = containers[i];
            if (c.querySelector(".message-recall-area")) continue;
            const textEl = c.querySelector(".text-message");
            let text = (textEl ? textEl.textContent : c.textContent).trim();
            text = text.replace(/已读|未读/g, "").trim();
            if (text && text.length > 0) return text;
        }
        return "你好";
    """)
    return result or "你好"


def _send_reply(page: Page, reply_text: str) -> bool:
    """向输入框填入内容并发送。"""
    # 清空并填入内容（用 execCommand 触发框架的响应式更新）
    filled = _sr(page, f"""
        const pre = root.querySelector("pre.dzim-chat-input-container");
        if (!pre) return false;
        pre.focus();
        // 全选并删除
        document.execCommand("selectAll");
        document.execCommand("delete");
        // 插入文字（触发 input 事件）
        document.execCommand("insertText", false, {json.dumps(reply_text)});
        return true;
    """)

    if not filled:
        _p("  [发送] 未找到输入框")
        return False

    page.wait_for_timeout(400)

    # 点击 dzim-chat-input-send 内的发送按钮（不是右侧商品区的发送）
    clicked = _sr(page, """
        const sendArea = root.querySelector(".dzim-chat-input-send");
        if (!sendArea) return false;
        const btn = sendArea.querySelector("button");
        if (!btn) return false;
        btn.click();
        return true;
    """)

    if clicked:
        page.wait_for_timeout(800)
        _p(f"  [发送] 成功 ({len(reply_text)} 字)")
        return True

    # 备用：按 Enter 发送
    page.keyboard.press("Enter")
    page.wait_for_timeout(800)
    _p(f"  [发送] Enter 发送 ({len(reply_text)} 字)")
    return True


# ──────────────────────────────────────────────
# 主循环
# ──────────────────────────────────────────────

def run_autoreply():
    _acquire_lock()
    _p("=" * 50)
    _p("大众点评自动回复机器人 已启动")
    _p(f"轮询间隔: {POLL_INTERVAL}s | 模型: {MODEL_NAME}")
    _p("Ctrl+C 停止")
    _p("=" * 50)

    if not STORAGE_STATE_FILE.exists():
        _p("[错误] 未找到登录态，请先运行: python dianping_login.py")
        return

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=HEADLESS,
            args=["--disable-gpu", "--no-sandbox", "--disable-dev-shm-usage"],
        )
        context = browser.new_context(storage_state=str(STORAGE_STATE_FILE))
        page = context.new_page()

        page.goto(DIANPING_URL)
        page.wait_for_load_state("domcontentloaded")
        page.wait_for_timeout(5000)
        _p(f"[浏览器] 页面已加载")

        # 等待 shadow root 就绪
        for _ in range(20):
            ready = page.evaluate("""() => {
                const sr = document.querySelector("wujie-app")?.shadowRoot;
                if (!sr) return false;
                return sr.querySelectorAll(".chat-list-item").length > 0;
            }""")
            if ready:
                _p("[就绪] 会话列表加载完成，开始监控")
                break
            time.sleep(2)
        else:
            _p("[警告] 会话列表未就绪，继续尝试...")

        try:
            while True:
                candidates = _get_pending_conversations(page)

                # 去重 key = 用户名 + 最后消息预览（消息变化才触发新回复）
                new_candidates = [
                    c for c in candidates
                    if f"{c['name']}|{c['lastPreview']}" not in _replied
                ]

                if new_candidates:
                    names = [c["name"] for c in new_candidates]
                    _p(f"\n[扫描] 发现 {len(new_candidates)} 个需回复: {names}")
                else:
                    _p(f"[扫描] 暂无新消息 ({time.strftime('%H:%M:%S')})")

                for conv in new_candidates:
                    uid = conv["name"]
                    reply_key = f"{uid}|{conv['lastPreview']}"
                    _p(f"\n  → 处理: {uid}  [{conv['lastPreview'][:20]}]")

                    if not _click_conversation(page, uid):
                        _p(f"  [跳过] 点击失败")
                        continue

                    if _is_last_message_from_staff(page):
                        _p(f"  [跳过] 工作人员已回复，不重复发送")
                        _replied.add(reply_key)
                        continue

                    store_info = _get_store_info(page)
                    wechat = _detect_wechat(store_info)
                    last_msg = _get_last_customer_message(page)

                    _p(f"  店铺: {store_info[:50] or '未识别'}")
                    _p(f"  威信: {wechat}")
                    _p(f"  客户消息: {last_msg[:60]}")

                    qwen_text = _ask_qwen(last_msg, store_info)
                    reply = _build_reply(qwen_text, wechat)
                    _p(f"  回复: {reply[:80]}")

                    if _send_reply(page, reply):
                        _replied.add(reply_key)

                    time.sleep(3)

                # 定期刷新页面获取最新会话列表（新消息需要 reload 才能出现在 DOM）
                time.sleep(POLL_INTERVAL)
                page.goto(DIANPING_URL)
                page.wait_for_load_state("domcontentloaded")
                page.wait_for_timeout(4000)

        except KeyboardInterrupt:
            _p("\n[停止] 退出...")
        finally:
            try:
                state = context.storage_state()
                STORAGE_STATE_FILE.write_text(json.dumps(state), encoding="utf-8")
            except Exception:
                pass
            context.close()
            _release_lock()
            browser.close()


if __name__ == "__main__":
    run_autoreply()
