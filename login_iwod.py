from playwright.sync_api import sync_playwright

def main():
    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir="./browser_data",
            headless=False,
        )

        page = context.new_page()
        page.goto("https://www.iwod.cn/admin/membermanage", wait_until="domcontentloaded")

        print("浏览器已打开。")
        print("请在打开的页面里手动完成微信扫码登录。")
        print("登录完成后，确认已经进入会员管理或后台页面。")
        input("登录完成后，在这里按回车保存登录状态...")

        context.close()
        print("登录状态已保存到 ./browser_data")

if __name__ == "__main__":
    main()