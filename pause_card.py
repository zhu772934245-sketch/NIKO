from playwright.sync_api import sync_playwright, Page
from typing import Optional


class IWODService:
    def __init__(self, headless: bool = False):
        self.headless = headless

    def _get_context_and_page(self):
        p = sync_playwright().start()
        context = p.chromium.launch_persistent_context(
            user_data_dir="./browser_data",
            headless=self.headless,
        )
        page = context.new_page()
        return p, context, page

    def _switch_store(self, page: Page, store: str) -> bool:
        try:
            print(f"→ 切换店铺: {store}")
            page.locator(".ant-select").first.locator(".ant-select-selector").click()
            page.wait_for_selector(
                ".ant-select-dropdown:not([style*='display: none'])",
                timeout=5000,
            )
            page.wait_for_timeout(1000)

            dropdown = page.locator(".ant-select-dropdown:not([style*='display: none'])")
            option = (
                dropdown.locator(".rc-virtual-list-holder-inner > div")
                .filter(has_text=store)
                .first
            )
            option.wait_for(state="visible", timeout=5000)
            option.click(force=True)

            page.locator('button:has-text("搜 索")').first.click()
            page.wait_for_timeout(2000)
            print("✓ 店铺切换完成")
            return True
        except Exception as e:
            print(f"✗ 切店失败: {e}")
            return False

    def _open_member_manage(self, page: Page):
        page.goto("https://www.iwod.cn/admin/membermanage")
        page.wait_for_load_state("domcontentloaded")
        page.wait_for_timeout(3000)
        print("✓ 页面已打开")

        current_url = page.url
        print(f"当前页面: {current_url}")

        if "wechatredirect" in current_url or "login" in current_url:
            raise Exception("当前未登录 iwod，请先运行 login_iwod.py 完成扫码登录。")

    def _search_member(self, page: Page, keyword: str):
        print(f"→ 搜索会员: {keyword}")
        search_box = page.get_by_placeholder("搜索会员名、手机号")
        search_box.wait_for(state="visible", timeout=10000)
        search_box.fill(keyword)
        page.wait_for_timeout(500)

        member_search_btn = page.locator('button:has-text("搜 索")').last
        member_search_btn.click()

        try:
            page.wait_for_selector("text=无更多数据加载", state="visible", timeout=5000)
        except Exception:
            page.wait_for_timeout(3000)

    def _enter_member_detail(self, page: Page, keyword: str):
        print("→ 进入会员详情")

        # 优先找“详情”
        detail_locators = [
            page.get_by_text("详情"),
            page.locator("a:has-text('详情')"),
            page.locator("button:has-text('详情')"),
        ]

        for locator in detail_locators:
            try:
                locator.first.click(timeout=3000)
                page.wait_for_timeout(2000)
                print("✓ 已通过详情按钮进入会员详情")
                return
            except Exception:
                pass

        # 不行就点整行
        member_item = page.locator("li").filter(has_text=keyword).first
        member_item.wait_for(state="visible", timeout=10000)
        member_item.click()
        page.wait_for_timeout(2000)
        print("✓ 已通过列表项进入会员详情")

    def _open_member_card_info(self, page: Page):
        print("→ 打开会员卡信息")

        for text in ["会员卡信息", "会员卡", "卡信息", "购卡信息"]:
            try:
                page.get_by_text(text, exact=False).first.click(timeout=3000)
                page.wait_for_timeout(1500)
                print(f"✓ 已点击: {text}")
                return
            except Exception:
                pass

        body_text = page.locator("body").inner_text()
        print("===== 当前页面前2000字 =====")
        print(body_text[:2000])
        print("===== 文本结束 =====")
        raise Exception("未找到“会员卡信息”相关入口")

    def _click_card_detail(self, page: Page):
        print("→ 打开会员卡详情")

        locators = [
            page.get_by_text("详情"),
            page.locator("a:has-text('详情')"),
            page.locator("button:has-text('详情')"),
        ]

        for locator in locators:
            try:
                locator.last.click(timeout=3000)
                page.wait_for_timeout(1500)
                print("✓ 已进入会员卡详情")
                return
            except Exception:
                pass

        raise Exception("未找到会员卡详情按钮")

    def _click_pause_button(self, page: Page):
        print("→ 点击停卡按钮")

        for text in ["停卡", "暂停", "冻结", "停卡操作"]:
            try:
                page.get_by_text(text, exact=False).first.click(timeout=3000)
                page.wait_for_timeout(1500)
                print(f"✓ 已点击: {text}")
                return
            except Exception:
                pass

        raise Exception("未找到停卡按钮")

    def _click_delay_button(self, page: Page):
        print("→ 点击延期按钮")

        for text in ["延期", "续期", "顺延"]:
            try:
                page.get_by_text(text, exact=False).first.click(timeout=3000)
                page.wait_for_timeout(1500)
                print(f"✓ 已点击: {text}")
                return
            except Exception:
                pass

        raise Exception("未找到延期按钮")

    def _fill_pause_form(self, page: Page, pause_days: int, reason: str = "停卡"):
        print("→ 填写停卡表单")

        inputs = page.locator("input")
        input_count = inputs.count()
        print(f"当前页面 input 数量: {input_count}")

        if input_count >= 2:
            inputs.nth(input_count - 2).fill(str(pause_days))
            inputs.nth(input_count - 1).fill(reason)
            print(f"✓ 已填写停卡天数: {pause_days}")
            print(f"✓ 已填写停卡原因: {reason}")
            return

        raise Exception("未找到停卡弹窗中的输入框")

    def _fill_delay_form(self, page: Page, delay_days: int):
        print("→ 填写延期表单")

        inputs = page.locator("input")
        input_count = inputs.count()
        print(f"当前页面 input 数量: {input_count}")

        if input_count >= 1:
            inputs.nth(input_count - 1).fill(str(delay_days))
            print(f"✓ 已填写延期天数: {delay_days}")
            return

        raise Exception("未找到延期输入框")

    def _submit_action(self, page: Page):
        print("→ 提交")

        for text in ["提交", "确定", "保存", "确认"]:
            try:
                page.get_by_text(text, exact=False).last.click(timeout=3000)
                page.wait_for_timeout(3000)
                print(f"✓ 已点击提交按钮: {text}")
                return
            except Exception:
                pass

        raise Exception("未找到提交按钮")

    def create_member_and_bind_card(self, store, name, phone, card_type, amount):
        p, context, page = self._get_context_and_page()

        try:
            print("=" * 60)
            print("开始执行自动录入")
            print("=" * 60)

            page.goto("https://www.iwod.cn/admin/membermanage")
            page.wait_for_load_state("networkidle")
            print("✓ 页面加载完成")

            if store:
                self._switch_store(page, store)

            print(f"\n→ 查询会员: {phone}")

            search_box = page.get_by_placeholder("搜索会员名、手机号")
            search_box.fill(phone)
            page.wait_for_timeout(500)

            member_search_btn = page.locator('button:has-text("搜 索")').last
            member_search_btn.click()

            try:
                page.wait_for_selector("text=无更多数据加载", state="visible", timeout=5000)
            except Exception:
                page.wait_for_timeout(3000)

            list_items = page.locator("li").filter(has_text=phone)
            exists = False

            try:
                count = list_items.count()
                print(f"查询结果数量: {count}")

                if count > 0:
                    first_item_text = list_items.first.inner_text()
                    print(f"命中内容: {first_item_text}")

                    if phone in first_item_text or name in first_item_text:
                        exists = True
                        print("老会员 → 绑卡")
                    else:
                        print("新会员 → 添加")
                else:
                    print("新会员 → 添加")
            except Exception as e:
                print(f"查询出错, 默认新会员: {e}")
                exists = False

            if exists:
                bind_btn = page.get_by_role("button", name="会员绑卡")
                bind_btn.wait_for(state="visible", timeout=5000)
                bind_btn.click()
                page.wait_for_timeout(3000)
            else:
                add_btn = page.get_by_role("button", name="添加会员")
                add_btn.wait_for(state="visible", timeout=5000)
                add_btn.click()

                name_input = page.get_by_role("textbox", name="* 姓名")
                name_input.wait_for(state="visible", timeout=8000)
                name_input.fill(name)

                page.get_by_role("textbox", name="* 手机号").fill(phone)
                page.wait_for_timeout(500)
                page.get_by_role("button", name="保存并绑定会员卡").click()
                page.wait_for_timeout(5000)

            try:
                box = page.get_by_role("combobox", name="* 绑定会员")
                box.wait_for(state="visible", timeout=10000)
                box.click()
                box.fill(phone)
                page.wait_for_timeout(1000)

                option = (
                    page.locator(".ant-select-dropdown:not([style*='display: none'])")
                    .locator(f"div:has-text('{phone}')")
                    .first
                )
                option.wait_for(state="visible", timeout=5000)
                option.click(force=True)
                print("✓ 已选择绑定会员")

            except Exception as e:
                print(f"会员可能已自动选中 / 绑定会员选择异常: {e}")

            card_box = page.get_by_role("combobox", name="* 会员卡类型")
            card_box.wait_for(state="visible", timeout=10000)
            page.wait_for_timeout(1000)
            card_box.click()
            card_box.fill(card_type)
            page.wait_for_timeout(1000)
            page.get_by_text(card_type, exact=False).first.click()
            print("✓ 已选择卡类型")

            try:
                print("→ 选择支付方式: 其他")
                print("select 数量:", page.locator(".ant-select-selector").count())

                payment_select = page.locator(".ant-select-selector").nth(3)
                payment_select.wait_for(state="visible", timeout=5000)
                payment_select.click()
                page.wait_for_timeout(800)

                payment_dropdown = page.locator(".ant-select-dropdown:not([style*='display: none'])")
                payment_option = (
                    payment_dropdown.locator(".rc-virtual-list-holder-inner > div")
                    .filter(has_text="其他")
                    .first
                )
                payment_option.wait_for(state="visible", timeout=5000)
                payment_option.click(force=True)

                page.wait_for_timeout(500)
                print("✓ 已选择支付方式: 其他")
            except Exception as e:
                print(f"✗ 支付方式选择失败: {e}")
                raise

            try:
                price_box = page.locator("label:has-text('售价')").locator("xpath=..").locator("input").first
                price_box.wait_for(state="visible", timeout=5000)
                price_box.fill(str(amount))
                print(f"✓ 已填写售价: {amount}")
            except Exception:
                try:
                    price_box = (
                        page.locator("text=售价")
                        .locator("xpath=ancestor::*[1]/following-sibling::*//input")
                        .first
                    )
                    price_box.wait_for(state="visible", timeout=5000)
                    price_box.fill(str(amount))
                    print(f"✓ 已填写售价: {amount}")
                except Exception as e:
                    print(f"✗ 售价输入失败: {e}")
                    raise

            page.mouse.wheel(0, 3000)
            page.wait_for_timeout(800)
            page.mouse.wheel(0, 3000)
            page.wait_for_timeout(800)
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.wait_for_timeout(1200)

            save_submit_btn = page.locator('button:has-text("保 存")').last
            save_submit_btn.wait_for(state="visible", timeout=5000)
            save_submit_btn.click(force=True)
            print("✓ 已点击保存按钮")

            page.wait_for_timeout(3000)

            body_text = page.locator("body").inner_text()
            print("提交后页面片段：")
            print(body_text[:1000])

            if "请选择" in body_text or "必填" in body_text or "请输入" in body_text or "错误" in body_text:
                raise Exception("表单可能未通过校验，请检查页面提示")
            else:
                print("✓ 未检测到明显校验错误，请继续核对是否真正保存")

        except Exception as e:
            print("错误:", e)
            raise

        finally:
            context.close()
            p.stop()

    def pause_card(
        self,
        store: Optional[str],
        phone: str,
        pause_days: int,
        name: Optional[str] = None,
        card_keyword: Optional[str] = None,
    ):
        p, context, page = self._get_context_and_page()

        try:
            print("=" * 60)
            print("开始执行会员卡停卡")
            print("=" * 60)
            print({
                "店铺": store,
                "姓名": name,
                "手机号": phone,
                "停卡天数": pause_days,
                "卡关键字": card_keyword,
            })

            self._open_member_manage(page)

            if store:
                self._switch_store(page, store)

            # 1. 搜索会员
            self._search_member(page, phone or name)

            # 2. 点击会员详情（这里是第一层详情，点击后会跳转新页面）
                        # 2. 点击会员详情（第一层详情）
            detail_clicked = False
            detail_locators = [
                page.get_by_text("详情"),
                page.locator("a:has-text('详情')"),
                page.locator("button:has-text('详情')"),
            ]

            for locator in detail_locators:
                try:
                    locator.first.click(timeout=3000)
                    detail_clicked = True
                    print("✓ 已点击会员详情，等待跳转新页面")
                    break
                except Exception:
                    pass

            if not detail_clicked:
                raise Exception("未找到会员详情按钮")

            page.wait_for_load_state("domcontentloaded")
            page.wait_for_timeout(5000)
            print(f"✓ 当前页面: {page.url}")

            # 调试：打印当前页面文字
            body_text = page.locator("body").inner_text()
            print("===== 会员详情页前3000字 =====")
            print(body_text[:3000])
            print("===== 文本结束 =====")

            # 调试：列出所有包含“会员”“卡”“信息”的可见元素文本
            candidates = page.locator("text=/会员|卡|信息/")
            print("候选元素数量:", candidates.count())

            # 尝试更多可能的入口
            card_info_clicked = False

            candidate_locators = [
                page.get_by_role("tab", name="会员卡信息"),
                page.get_by_role("tab", name="会员卡"),
                page.get_by_role("button", name="会员卡信息"),
                page.get_by_role("button", name="会员卡"),
                page.get_by_role("link", name="会员卡信息"),
                page.get_by_role("link", name="会员卡"),
                page.locator("text=会员卡信息").first,
                page.locator("text=会员卡").first,
                page.locator("text=卡信息").first,
                page.locator("text=购卡信息").first,
                page.locator("[role='tab']").filter(has_text="会员卡").first,
                page.locator(".ant-tabs-tab").filter(has_text="会员卡").first,
                page.locator(".ant-menu-item").filter(has_text="会员卡").first,
            ]

            for locator in candidate_locators:
                try:
                    locator.click(timeout=3000)
                    page.wait_for_timeout(2000)
                    print("✓ 已点击会员卡信息相关入口")
                    card_info_clicked = True
                    break
                except Exception:
                    pass

            if not card_info_clicked:
                page.screenshot(path="member_detail_debug.png", full_page=True)
                raise Exception("未找到会员卡信息入口，已保存截图 member_detail_debug.png")

            # 3. 新页面点击“会员卡信息”
            card_info_clicked = False
            for text in ["会员卡信息", "会员卡", "卡信息", "购卡信息"]:
                try:
                    page.get_by_text(text, exact=False).first.click(timeout=5000)
                    card_info_clicked = True
                    print(f"✓ 已点击: {text}")
                    break
                except Exception:
                    pass

            if not card_info_clicked:
                body_text = page.locator("body").inner_text()
                print("===== 当前页面前2000字 =====")
                print(body_text[:2000])
                print("===== 文本结束 =====")
                raise Exception("未找到“会员卡信息”入口")

            page.wait_for_timeout(2000)

            # 4. 在会员卡列表中找到对应课程后的“详情”
            card_detail_clicked = False

            if card_keyword:
                try:
                    card_row = page.locator("tr, li, .ant-list-item, .ant-table-row").filter(
                        has_text=card_keyword
                    ).first
                    card_row.wait_for(state="visible", timeout=5000)

                    for locator in [
                        card_row.get_by_text("详情"),
                        card_row.locator("a:has-text('详情')"),
                        card_row.locator("button:has-text('详情')"),
                    ]:
                        try:
                            locator.click(timeout=3000)
                            card_detail_clicked = True
                            print(f"✓ 已点击课程[{card_keyword}]对应的详情")
                            break
                        except Exception:
                            pass
                except Exception as e:
                    print(f"按课程关键字查找详情失败: {e}")

            if not card_detail_clicked:
                # 如果没传课程名，或没匹配到，就先退化成点会员卡区域内第一个/最后一个详情
                detail_locators = [
                    page.get_by_text("详情"),
                    page.locator("a:has-text('详情')"),
                    page.locator("button:has-text('详情')"),
                ]

                for locator in detail_locators:
                    try:
                        locator.last.click(timeout=3000)
                        card_detail_clicked = True
                        print("✓ 已点击会员卡列表中的详情")
                        break
                    except Exception:
                        pass

            if not card_detail_clicked:
                raise Exception("未找到会员卡列表中的详情按钮")

            # 5. 跳到下一个页面
            page.wait_for_load_state("domcontentloaded")
            page.wait_for_timeout(3000)
            print(f"✓ 已进入卡详情页面: {page.url}")

            # 6. 点击停卡
            pause_clicked = False
            for text in ["停卡", "暂停", "冻结", "停卡操作"]:
                try:
                    page.get_by_text(text, exact=False).first.click(timeout=5000)
                    pause_clicked = True
                    print(f"✓ 已点击: {text}")
                    break
                except Exception:
                    pass

            if not pause_clicked:
                body_text = page.locator("body").inner_text()
                print("===== 卡详情页面前2000字 =====")
                print(body_text[:2000])
                print("===== 文本结束 =====")
                raise Exception("未找到停卡按钮")

            page.wait_for_timeout(1500)

            # 7. 填写停卡表单
            inputs = page.locator("input")
            input_count = inputs.count()
            print(f"当前页面 input 数量: {input_count}")

            if input_count >= 2:
                inputs.nth(input_count - 2).fill(str(pause_days))
                inputs.nth(input_count - 1).fill("停卡")
                print(f"✓ 已填写停卡天数: {pause_days}")
                print("✓ 已填写停卡原因: 停卡")
            else:
                raise Exception("未找到停卡弹窗中的输入框")

            # 8. 提交
            submit_clicked = False
            for text in ["提交", "确定", "保存", "确认"]:
                try:
                    page.get_by_text(text, exact=False).last.click(timeout=3000)
                    submit_clicked = True
                    print(f"✓ 已点击提交按钮: {text}")
                    break
                except Exception:
                    pass

            if not submit_clicked:
                raise Exception("未找到提交按钮")

            page.wait_for_timeout(3000)

            body_text = page.locator("body").inner_text()
            if "请选择" in body_text or "必填" in body_text or "请输入" in body_text or "错误" in body_text:
                raise Exception("停卡提交后疑似有表单校验错误，请检查页面")
            else:
                print("✓ 未检测到明显错误，停卡流程已执行完成")

        except Exception as e:
            print("✗ 停卡执行失败:", e)
            raise

        finally:
            context.close()
            p.stop()

    def delay_card(self, store: Optional[str], phone: str, delay_days: int, name: Optional[str] = None):
        p, context, page = self._get_context_and_page()

        try:
            print("=" * 60)
            print("开始执行会员卡延期")
            print("=" * 60)
            print({
                "店铺": store,
                "姓名": name,
                "手机号": phone,
                "延期天数": delay_days,
            })

            self._open_member_manage(page)

            if store:
                self._switch_store(page, store)

            self._search_member(page, phone or name)
            self._enter_member_detail(page, phone or name)
            self._open_member_card_info(page)
            self._click_card_detail(page)
            self._click_delay_button(page)
            self._fill_delay_form(page, delay_days)
            self._submit_action(page)

            body_text = page.locator("body").inner_text()
            if "请选择" in body_text or "必填" in body_text or "请输入" in body_text or "错误" in body_text:
                raise Exception("延期提交后疑似有表单校验错误，请检查页面")
            else:
                print("✓ 未检测到明显错误，延期流程已执行完成")

        except Exception as e:
            print("✗ 延期执行失败:", e)
            raise

        finally:
            context.close()
            p.stop()


if __name__ == "__main__":
    service = IWODService(headless=False)

    service.pause_card(
        store="LATTE 运动艺术空间",
        phone="13800138000",
        pause_days=3,
        name="测试会员"
    )

    # service.delay_card(
    #     store="LATTE 运动艺术空间",
    #     phone="13800138000",
    #     delay_days=7,
    #     name="测试会员"
    # )
