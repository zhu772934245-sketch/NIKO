"""
wechat_group_monitor.py

实时监控配置中的微信群，自动识别业务消息（停卡/延期/开卡），
执行 IWOD 操作后在群内回复详细结果。

逻辑：
  逐一轮询每个群 → OCR 截图 → 提取最新含业务关键词的消息
  → 与上次处理哈希比较 → 新消息则执行 task_pipeline.execute_task
  → 格式化结果回复到该群
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
import time
from typing import Optional

try:
    import uiautomation as auto
except ImportError:
    auto = None

from image_parser import detect_action, parse_text_to_task, get_ocr
from task_pipeline import execute_task
from wechat_bot_config import MONITOR_GROUPS, POLL_INTERVAL, REPLY_IN_GROUP
from wechat_group_sender import WeChatGroupSender

# ── 业务关键词快速过滤（OCR结果粗筛，避免每条都走完整解析）──────────────
_BUSINESS_KW = re.compile(
    r"停卡|延期|开卡|绑卡|办卡|续卡|创建会员|体验课|体验记录"
)

ACTION_CN = {
    "pause_card": "停卡",
    "delay_card": "延期",
    "create_member_and_bind_card": "开卡/绑卡",
    "trial_record": "体验课记录",
}


# ── 格式化群内回复消息 ──────────────────────────────────────────────────────

def _format_success_reply(task: dict, result_msg: str) -> str:
    action_cn = ACTION_CN.get(task.get("action", ""), task.get("action", "未知"))
    lines = [f"✅ 操作完成 | {action_cn}"]

    name = task.get("member_name") or task.get("name")
    if name:
        lines.append(f"会员：{name}")
    phone = task.get("phone")
    if phone:
        lines.append(f"电话：{phone}")
    card = task.get("card_name")
    if card:
        lines.append(f"卡名：{card}")
    days = task.get("days")
    if days:
        lines.append(f"天数：{days} 天")
    amount = task.get("amount")
    if amount:
        lines.append(f"金额：{amount} 元")
    store = task.get("store")
    if store:
        lines.append(f"店铺：{store}")

    # 附加 execute_task 返回的补充信息（问卷比对、录入验证等）
    extra = result_msg.strip()
    if extra and extra not in ("停卡执行完成", "延期执行完成", "开卡/绑卡执行完成"):
        lines.append(extra)

    return "\n".join(lines)


def _format_failure_reply(task: dict, error: str) -> str:
    action_cn = ACTION_CN.get(task.get("action", ""), task.get("action", "未知"))
    lines = [f"❌ 操作失败 | {action_cn}"]
    name = task.get("member_name") or task.get("name")
    phone = task.get("phone")
    identifier = name or phone or "（未识别）"
    lines.append(f"会员：{identifier}")
    lines.append(f"原因：{error}")
    return "\n".join(lines)


def _format_duplicate_reply(task: dict) -> str:
    action_cn = ACTION_CN.get(task.get("action", ""), "")
    name = task.get("member_name") or task.get("name") or ""
    return f"⚠️ 已跳过重复操作 | {action_cn} {name}".strip()


# ── 核心监控类 ──────────────────────────────────────────────────────────────

class WeChatGroupMonitor:
    def __init__(self):
        if auto is None:
            raise ImportError("未安装 uiautomation，请执行：pip install uiautomation")

        self.sender = WeChatGroupSender()
        # 每个群保存最后一条已处理消息的哈希，防止重复处理
        self._last_hash: dict[str, str] = {}

    # ── 工具方法 ──────────────────────────────────────────────────

    @staticmethod
    def _hash(text: str) -> str:
        return hashlib.md5(text.strip().encode("utf-8")).hexdigest()

    def _get_window(self):
        # 优先按窗口标题查找
        win = auto.WindowControl(searchDepth=1, Name="微信")
        if win.Exists(0, 0):
            return win
        # 微信最小化到托盘时标题可能消失，尝试按类名查找
        for cls in ("WeChatMainWndForPC", "WeChat"):
            win = auto.WindowControl(searchDepth=1, ClassName=cls)
            if win.Exists(0, 0):
                return win
        return auto.WindowControl(searchDepth=1, Name="微信")  # 返回空控件

    def _switch_to_chat(self, window, name: str, need_active: bool = False) -> bool:
        """切换到指定群/联系人（复用 wechat_reader 逻辑）。"""
        if need_active:
            window.SetActive()
            time.sleep(0.3)
        for ctrl_getter in [
            lambda: window.TextControl(Name=name, searchDepth=8),
            lambda: window.ListItemControl(Name=name, searchDepth=8),
            lambda: window.ButtonControl(Name=name, searchDepth=8),
        ]:
            try:
                ctrl = ctrl_getter()
                if ctrl.Exists(0, 0):
                    ctrl.Click()
                    time.sleep(0.8)
                    return True
            except Exception:
                pass

        # Ctrl+F 搜索兜底
        try:
            window.SendKeys("{Ctrl}f")
            time.sleep(0.8)
            edit = window.EditControl(searchDepth=8)
            if edit.Exists(1, 0):
                edit.SetValue(name)
                time.sleep(1.0)
                for locator in [
                    lambda: window.ListItemControl(Name=name, searchDepth=10),
                    lambda: window.TextControl(Name=name, searchDepth=10),
                ]:
                    try:
                        item = locator()
                        if item.Exists(2, 0):
                            item.Click()
                            time.sleep(0.8)
                            window.SendKeys("{Escape}")
                            return True
                    except Exception:
                        pass
            window.SendKeys("{Escape}")
        except Exception as e:
            print(f"  切换群失败（Ctrl+F）: {e}")

        return False

    def _screenshot_chat_area(self, window) -> list[dict]:
        """截图微信窗口聊天区域，OCR 返回带坐标的文字列表。"""
        tmp_path = os.path.join(tempfile.gettempdir(), "wechat_snap.png")
        window.CaptureToImage(tmp_path)

        try:
            from PIL import Image
            img = Image.open(tmp_path)
            w, h = img.size
            chat_x = min(300, w // 4)
            chat_img = img.crop((chat_x, 60, w, h - 60))
            chat_path = os.path.join(tempfile.gettempdir(), "wechat_chat_area.png")
            chat_img.save(chat_path)
        except ImportError:
            chat_path = tmp_path
            chat_x = 0

        result = get_ocr().predict(chat_path)
        items = []
        if not result:
            return items

        try:
            page = result[0]
            texts = page.get("rec_texts", [])
            scores = page.get("rec_scores", [])
            boxes = page.get("rec_boxes")
            offset_x = chat_x if chat_path != tmp_path else 0

            for i, text in enumerate(texts):
                text = str(text).strip()
                if not text:
                    continue
                try:
                    if scores and float(scores[i]) < 0.5:
                        continue
                except Exception:
                    pass
                cx, cy = 0, 0
                try:
                    if boxes is not None and i < len(boxes):
                        b = boxes[i]
                        cx = int((b[0] + b[2]) / 2) + offset_x
                        cy = int((b[1] + b[3]) / 2) + 60
                except Exception:
                    pass
                items.append({"text": text, "cx": cx, "cy": cy})
        except Exception as e:
            print(f"  OCR 解析失败: {e}")

        return items

    def _find_latest_business_message(self, items: list[dict]) -> Optional[str]:
        """
        从 OCR 结果中找最靠下（最新）的含业务关键词的消息行。
        同时拼接相邻的行，避免OCR把一条消息切成多行。
        """
        # 按 cy 排序（从上到下）
        sorted_items = sorted(items, key=lambda x: x["cy"])

        # 把临近行（cy 差 < 30px）合并成一个文本块
        blocks: list[str] = []
        current_lines: list[str] = []
        last_cy = -999

        for item in sorted_items:
            if item["cy"] - last_cy > 30 and current_lines:
                blocks.append(" ".join(current_lines))
                current_lines = []
            current_lines.append(item["text"])
            last_cy = item["cy"]
        if current_lines:
            blocks.append(" ".join(current_lines))

        # 从最后一个块往前找含业务关键词的块
        for block in reversed(blocks):
            if _BUSINESS_KW.search(block):
                return block

        return None

    # ── 主处理逻辑 ──────────────────────────────────────────────────────

    def _ensure_visible(self, window) -> bool:
        """
        如果窗口被最小化或隐藏，则恢复它（不抢焦点）。
        返回 True 表示窗口可正常截图。
        """
        try:
            # WindowState: 1=Normal, 2=Minimized, 3=Maximized
            state = window.GetWindowPattern().WindowVisualState
            if state == auto.WindowVisualState.Minimized:
                window.Restore()
                time.sleep(0.6)
        except Exception:
            pass
        return window.Exists(0, 0)

    def _screenshot_full_passive(self, window) -> tuple[list[dict], int]:
        """
        后台截图整个微信窗口（不激活），OCR 返回带坐标结果。
        返回 (items, img_width)，img_width 用于动态计算左侧列表区边界。
        窗口在后台（不最小化）时可正常捕获画面。
        """
        tmp_path = os.path.join(tempfile.gettempdir(), "wechat_full_snap.png")
        try:
            window.CaptureToImage(tmp_path)
        except Exception as e:
            print(f"  截图失败: {e}")
            return [], 0

        # 读取图片宽度，用于后续相对定位
        img_width = 0
        try:
            from PIL import Image as _PIL_Image
            with _PIL_Image.open(tmp_path) as _im:
                img_width = _im.width
        except Exception:
            pass

        result = get_ocr().predict(tmp_path)
        items = []
        if not result:
            return items, img_width
        try:
            page = result[0]
            texts = page.get("rec_texts", [])
            scores = page.get("rec_scores", [])
            boxes = page.get("rec_boxes")
            for i, text in enumerate(texts):
                text = str(text).strip()
                if not text:
                    continue
                try:
                    if scores and float(scores[i]) < 0.5:
                        continue
                except Exception:
                    pass
                cx, cy = 0, 0
                try:
                    if boxes is not None and i < len(boxes):
                        b = boxes[i]
                        cx = int((b[0] + b[2]) / 2)
                        cy = int((b[1] + b[3]) / 2)
                except Exception:
                    pass
                items.append({"text": text, "cx": cx, "cy": cy})
        except Exception as e:
            print(f"  OCR解析失败: {e}")
        return items, img_width

    def process_group(self, group_name: str):
        """
        被动监控策略：
        1. 后台截图整个窗口，不激活、不抢焦点
        2. 先检测左侧列表区是否出现业务关键词（群消息预览）
        3. 只有检测到时才激活窗口 → 切群 → 读聊天区 → 执行 → 回复
        """
        window = self._get_window()
        if not window.Exists(0, 0):
            print("  微信窗口未检测到，跳过本轮")
            return

        # 确保不是最小化（最小化时截图无效）
        self._ensure_visible(window)

        # ── 阶段1：后台被动截图，不激活窗口 ──────────────────────────
        all_items, img_width = self._screenshot_full_passive(window)
        if not all_items:
            return

        # 左侧列表区边界：微信左侧面板约占窗口宽度的 30%，最小 200px
        # 使用相对比例避免硬编码在不同窗口大小下出错
        left_boundary = max(200, int(img_width * 0.30)) if img_width > 0 else 350
        left_items = [it for it in all_items if it["cx"] < left_boundary]
        left_has_business = any(_BUSINESS_KW.search(it["text"]) for it in left_items)

        # 同时检查当前聊天区（已在目标群时直接读）
        chat_items = [it for it in all_items if it["cx"] >= left_boundary]
        msg_text = self._find_latest_business_message(chat_items)

        if not left_has_business and not msg_text:
            return  # 无业务消息，静默跳过，不激活窗口

        # ── 阶段2：有业务消息，激活并切到目标群 ─────────────────────
        print(f"  [检测] 左侧有业务预览={left_has_business}  当前聊天有消息={bool(msg_text)}")

        if not msg_text or left_has_business:
            # 需要切换到目标群
            if not self._switch_to_chat(window, group_name, need_active=True):
                print(f"  无法切换到群「{group_name}」")
                return
            time.sleep(0.5)
            items = self._screenshot_chat_area(window)
            msg_text = self._find_latest_business_message(items)

        if not msg_text:
            return

        msg_hash = self._hash(msg_text)
        if msg_hash == self._last_hash.get(group_name):
            return  # 已处理，跳过

        print(f"\n[{group_name}] 检测到业务消息：{msg_text[:80]}")

        # 解析 → 执行 → 回复
        try:
            task = parse_text_to_task(msg_text)
            if not task.get("action"):
                print(f"  解析失败：未识别到动作，跳过")
                self._last_hash[group_name] = msg_hash
                return

            print(f"  解析结果：action={task.get('action')} name={task.get('member_name')} phone={task.get('phone')}")

            result_msg = execute_task(task, headless=False)
            print(f"  执行结果：{result_msg}")

            self._last_hash[group_name] = msg_hash

            if not REPLY_IN_GROUP:
                return

            if result_msg.startswith("Duplicate task skipped"):
                reply = _format_duplicate_reply(task)
            else:
                reply = _format_success_reply(task, result_msg)

            self.sender.send_to_group(reply, group_name)

        except Exception as e:
            err_str = str(e)
            print(f"  执行出错：{err_str}")
            self._last_hash[group_name] = msg_hash

            if REPLY_IN_GROUP:
                task_for_reply = {}
                try:
                    task_for_reply = parse_text_to_task(msg_text)
                except Exception:
                    pass
                reply = _format_failure_reply(task_for_reply, err_str)
                try:
                    self.sender.send_to_group(reply, group_name)
                except Exception:
                    pass

    def run(self):
        """主循环：轮询所有配置的群。"""
        print(f"群消息监控已启动，监控群：{MONITOR_GROUPS}")
        print(f"轮询间隔：{POLL_INTERVAL}s，群内回复：{REPLY_IN_GROUP}")

        while True:
            for group in MONITOR_GROUPS:
                try:
                    self.process_group(group)
                except KeyboardInterrupt:
                    raise
                except Exception as e:
                    print(f"  [{group}] 轮询异常：{e}")
                time.sleep(POLL_INTERVAL)
