"""
wechat_group_sender.py
向指定微信群/联系人发送消息，使用剪贴板粘贴中文（避免 SendKeys 乱码）。
"""

import time
import subprocess

try:
    import uiautomation as auto
except ImportError:
    auto = None


def _copy_to_clipboard(text: str):
    """将文本写入 Windows 剪贴板（纯 PowerShell，无需第三方库）"""
    escaped = text.replace("'", "''")
    cmd = f'powershell -command "Set-Clipboard -Value \'{escaped}\'"'
    subprocess.run(cmd, shell=True, check=False)


class WeChatGroupSender:
    """向指定群/窗口发送消息。"""

    MAX_CHUNK = 400  # 单条消息最大字符数

    def __init__(self):
        if auto is None:
            raise ImportError("未安装 uiautomation，请执行：pip install uiautomation")

    def _get_window(self):
        win = auto.WindowControl(searchDepth=1, Name="微信")
        if win.Exists(0, 0):
            return win
        for cls in ("WeChatMainWndForPC", "WeChat"):
            win = auto.WindowControl(searchDepth=1, ClassName=cls)
            if win.Exists(0, 0):
                return win
        return auto.WindowControl(searchDepth=1, Name="微信")

    def _switch_to_chat(self, window, name: str) -> bool:
        """切换到指定群/联系人，优先控件直接点击，失败则用 Ctrl+F 搜索。"""
        # 方式1：直接匹配列表项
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

        # 方式2：Ctrl+F 搜索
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
                            print(f"已通过搜索切换到：{name}")
                            window.SendKeys("{Escape}")
                            return True
                    except Exception:
                        pass
            window.SendKeys("{Escape}")
        except Exception as e:
            print(f"Ctrl+F 搜索失败: {e}")

        return False

    def _send_chunk(self, window, text: str):
        """向当前聊天发送一段文本（剪贴板粘贴）。"""
        _copy_to_clipboard(text)
        time.sleep(0.3)
        edit = window.EditControl(searchDepth=8)
        if not edit.Exists(1, 0):
            raise RuntimeError("未找到微信输入框")
        edit.Click()
        time.sleep(0.2)
        window.SendKeys("{Ctrl}v")
        time.sleep(0.3)
        window.SendKeys("{Enter}")
        time.sleep(0.5)

    def send_to_group(self, text: str, group_name: str) -> bool:
        """
        向指定群发送消息，自动切换群并分段发送。
        返回 True 表示成功，False 表示微信窗口不存在或切换失败。
        """
        win = self._get_window()
        if not win.Exists(0, 0):
            print("[Sender] 未检测到微信窗口")
            return False

        win.SetActive()
        time.sleep(0.3)

        if not self._switch_to_chat(win, group_name):
            print(f"[Sender] 无法切换到群：{group_name}")
            return False

        # 分段发送（超过 MAX_CHUNK 的消息拆为多条）
        chunks = [text[i:i + self.MAX_CHUNK] for i in range(0, len(text), self.MAX_CHUNK)]
        for chunk in chunks:
            self._send_chunk(win, chunk)

        print(f"[Sender] 已发送到「{group_name}」({len(text)} 字符)")
        return True
