import time
import hashlib
import os
import re
import tempfile

try:
    import pyperclip
except ImportError:
    pyperclip = None

try:
    import uiautomation as auto
except ImportError:
    auto = None


# 匹配 #执行 指令的宽松正则（支持全角#、空格等）
_CMD_PATTERN = re.compile(r"[#＃]\s*执行")


class WeChatReader:
    def __init__(self, mode: str = "manual", target_name: str = "文件传输助手"):
        self.mode = mode
        self.target_name = target_name
        self.last_hash = ""
        self._uia_works = True  # set False after first failed UIA lookup

    @staticmethod
    def _hash_text(text: str) -> str:
        return hashlib.md5(text.strip().encode("utf-8")).hexdigest()

    def _get_wechat_window(self):
        if auto is None:
            raise Exception("未安装 uiautomation，请先执行：pip install uiautomation")
        return auto.WindowControl(searchDepth=1, Name="微信")

    def _get_window_rect(self, window):
        try:
            rect = window.BoundingRectangle
            return rect.left, rect.top, rect.width(), rect.height()
        except Exception:
            return 0, 0, 1200, 800

    def _screenshot_window(self, window) -> str:
        """截图整个微信窗口，返回临时文件路径"""
        tmp_path = os.path.join(tempfile.gettempdir(), "wechat_snap.png")
        window.CaptureToImage(tmp_path)
        return tmp_path

    def _ocr_with_coords(self, img_path) -> list[dict]:
        """
        OCR 并返回带坐标的结果列表：
        [{"text": "...", "cx": 123, "cy": 456}, ...]
        """
        from image_parser import get_ocr
        result = get_ocr().predict(img_path)

        items = []
        try:
            if result is None or len(result) == 0:
                return items
        except Exception:
            return items

        try:
            page = result[0]
            texts = page.get("rec_texts", [])
            scores = page.get("rec_scores", [])
            boxes = page.get("rec_boxes")  # numpy array shape (N, 4): [x1, y1, x2, y2]

            for i, text in enumerate(texts):
                text = str(text).strip()
                if not text:
                    continue
                # 过滤低置信度
                try:
                    if scores and float(scores[i]) < 0.5:
                        continue
                except Exception:
                    pass
                # 中心坐标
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
            print(f"OCR 解析失败: {e}")

        print(f"OCR 识别到 {len(items)} 个文字区域")
        return items

    def _click_in_window(self, window, rel_x: int, rel_y: int):
        """在微信窗口内点击相对坐标 (rel_x, rel_y)"""
        try:
            import pyautogui
            win_left, win_top, _, _ = self._get_window_rect(window)
            abs_x = win_left + rel_x
            abs_y = win_top + rel_y
            pyautogui.click(abs_x, abs_y)
            print(f"已点击窗口坐标 ({rel_x}, {rel_y}) → 屏幕 ({abs_x}, {abs_y})")
        except ImportError:
            # 没有 pyautogui，尝试用 uiautomation 发送点击
            print("pyautogui 未安装，尝试备用点击方式")
            try:
                win_left, win_top, _, _ = self._get_window_rect(window)
                auto.Click(win_left + rel_x, win_top + rel_y)
            except Exception as e:
                print(f"备用点击失败: {e}")

    def _read_chat_messages(self, window, snap_path: str | None = None) -> list[dict]:
        """截图+OCR 当前聊天区域（跳过左侧列表）。snap_path 已存在时跳过重新截图。"""
        tmp_path = snap_path or self._screenshot_window(window)

        try:
            from PIL import Image
            img = Image.open(tmp_path)
            w, h = img.size
            # 跳过左侧导航栏（约 300px）和顶部标题栏（约 60px）
            chat_x = min(300, w // 4)
            chat_img = img.crop((chat_x, 60, w, h - 60))
            # 保存裁剪后的图
            chat_path = os.path.join(tempfile.gettempdir(), "wechat_chat_area.png")
            chat_img.save(chat_path)
            items = self._ocr_with_coords(chat_path)
            # 坐标偏移回原图
            for item in items:
                item["cx"] += chat_x
                item["cy"] += 60
        except ImportError:
            items = self._ocr_with_coords(tmp_path)

        return items

    def _find_execute_in_items(self, items: list[dict]) -> str | None:
        """从 OCR 结果中找最下面的 #执行 指令行"""
        matches = [it for it in items if _CMD_PATTERN.search(it["text"])]
        if not matches:
            return None
        # 取 cy 最大（最靠下）的那条，通常是最新消息
        matches.sort(key=lambda x: x["cy"], reverse=True)
        return matches[0]["text"].strip()

    def _navigate_to_chat_by_click(self, window, list_matches: list[dict]) -> bool:
        """点击聊天列表中含 #执行 预览的条目。list_matches 是已过滤好的条目。"""
        if not list_matches:
            return False
        list_matches.sort(key=lambda x: x["cy"], reverse=True)
        target = list_matches[0]
        print(f"在聊天列表中发现 #执行 预览，点击打开: '{target['text']}' @ ({target['cx']}, {target['cy']})")
        self._click_in_window(window, target["cx"], target["cy"])
        return True

    def _switch_to_target_chat(self, window):
        """尝试用 UIA 控件方式切换到目标聊天。失败后记录，后续轮询跳过。"""
        if not self._uia_works:
            return False

        for ctrl_getter in [
            lambda: window.TextControl(Name=self.target_name, searchDepth=8),
            lambda: window.ListItemControl(Name=self.target_name, searchDepth=8),
            lambda: window.ButtonControl(Name=self.target_name, searchDepth=8),
            lambda: window.PaneControl(Name=self.target_name, searchDepth=8),
        ]:
            try:
                ctrl = ctrl_getter()
                if ctrl.Exists(0, 0):
                    ctrl.Click()
                    time.sleep(1)
                    print(f"已切换到聊天：{self.target_name}")
                    return True
            except Exception:
                pass

        try:
            window.SendKeys("{Ctrl}f")
            time.sleep(0.8)
            edit = window.EditControl(searchDepth=8)
            if edit.Exists(1, 0):
                edit.SetValue(self.target_name)
                time.sleep(1.0)
                for locator in [
                    lambda: window.ListItemControl(Name=self.target_name, searchDepth=10),
                    lambda: window.TextControl(Name=self.target_name, searchDepth=10),
                ]:
                    try:
                        item = locator()
                        if item.Exists(2, 0):
                            item.Click()
                            time.sleep(1)
                            print(f"已通过搜索切换到聊天：{self.target_name}")
                            return True
                    except Exception:
                        pass
            window.SendKeys("{Escape}")
        except Exception as e:
            print(f"Ctrl+F 搜索失败: {e}")

        self._uia_works = False
        return False

    def get_latest_message(self):
        if self.mode == "manual":
            text = input("\n请输入消息内容（输入 quit 退出）：").strip()
            if text.lower() in ["quit", "exit"]:
                return "__EXIT__"
            return text

        if self.mode == "clipboard":
            if pyperclip is None:
                raise Exception("未安装 pyperclip，请先执行：pip install pyperclip")
            text = pyperclip.paste().strip()
            if not text:
                return None
            current_hash = self._hash_text(text)
            if current_hash == self.last_hash:
                return None
            self.last_hash = current_hash
            return text

        if self.mode in ("wechat_window", "wechat_screenshot"):
            try:
                window = self._get_wechat_window()
                if not window.Exists(0, 0):
                    print("未检测到微信窗口")
                    return None

                window.SetActive()
                time.sleep(0.3)

                # 尝试 UIA 方式切换到目标聊天（新版微信多半失败）
                self._switch_to_target_chat(window)

                # 截图 + OCR 整个窗口
                tmp_path = self._screenshot_window(window)
                all_items = self._ocr_with_coords(tmp_path)

                if not all_items:
                    return None

                # 左侧列表区（cx < 350）中含 #执行 的预览条目
                list_view_cmd = [it for it in all_items if _CMD_PATTERN.search(it["text"]) and it["cx"] < 350]
                if list_view_cmd:
                    self._navigate_to_chat_by_click(window, list_view_cmd)
                    time.sleep(1.5)
                    # 重新截图读取聊天内容（不复用旧截图，此时已切换到聊天）
                    all_items = self._read_chat_messages(window)

                # 从聊天区域找 #执行 指令
                cmd = self._find_execute_in_items(all_items)
                if cmd:
                    current_hash = self._hash_text(cmd)
                    if current_hash == self.last_hash:
                        return None
                    self.last_hash = current_hash
                    print(f"检测到指令：{cmd}")
                    return cmd

                return None

            except Exception as e:
                print(f"读取微信失败：{e}")
                return None

        raise Exception(f"不支持的读取模式：{self.mode}")

    def loop_wait_message(self, interval: float = 2.0):
        while True:
            msg = self.get_latest_message()
            if msg == "__EXIT__":
                return "__EXIT__"
            if msg:
                return msg
            time.sleep(interval)
