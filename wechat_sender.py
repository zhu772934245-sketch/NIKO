try:
    import uiautomation as auto
except ImportError:
    auto = None


class WeChatSender:
    def __init__(self, target_name: str = "文件传输助手"):
        self.target_name = target_name

    def _get_wechat_window(self):
        if auto is None:
            raise Exception("未安装 uiautomation，请先执行：pip install uiautomation")
        return auto.WindowControl(searchDepth=1, Name="微信")

    def send_text(self, text: str):
        window = self._get_wechat_window()
        if not window.Exists(0, 0):
            raise Exception("未检测到微信窗口")

        window.SetActive()

        edit = window.EditControl()
        if not edit.Exists(0, 0):
            raise Exception("未找到微信输入框")

        edit.Click()
        edit.SendKeys(text)
        edit.SendKeys("{Enter}")
        return True