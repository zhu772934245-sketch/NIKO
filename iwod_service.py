import re
from playwright.sync_api import sync_playwright, Page
from typing import Optional
from store_utils import normalize_store


class IWODService:
    def __init__(self, headless: bool = False):
        self.headless = headless

    # ─────────────────────────────────────────────
    #  基础工具方法
    # ─────────────────────────────────────────────

    def _get_context_and_page(self):
        p = sync_playwright().start()
        context = p.chromium.launch_persistent_context(
            user_data_dir="./browser_data",
            headless=self.headless,
        )
        page = context.new_page()
        return p, context, page

    def _compact_store_text(self, text: str) -> str:
        return re.sub(r"\s+", "", (text or "")).lower()

    def _store_matches(self, candidate_text: str, target_store: str) -> bool:
        candidate = (candidate_text or "").strip()
        target = (target_store or "").strip()
        if not candidate or not target:
            return False

        normalized_candidate = normalize_store(candidate, default=candidate)
        normalized_target = normalize_store(target, default=target)
        if normalized_candidate == normalized_target:
            return True

        compact_candidate = self._compact_store_text(candidate)
        compact_target = self._compact_store_text(target)
        return compact_target in compact_candidate or compact_candidate in compact_target

    def _get_selected_store_text(self, page: Page) -> str:
        for selector in [
            ".ant-select-selection-item",
            ".ant-select-selector .ant-select-selection-search + span",
            ".ant-select-selector",
        ]:
            try:
                text = page.locator(selector).first.inner_text().strip()
                if text:
                    return text
            except Exception:
                pass

        return ""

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

    # ─────────────────────────────────────────────
    #  停卡专用私有方法（来自 IWODPauseService）
    # ─────────────────────────────────────────────

    def _search_member(self, page: Page, phone: str, name: str = ""):
        search_keyword = phone if phone else name
        print(f"→ 查询会员: {search_keyword}")

        search_box = page.get_by_placeholder("搜索会员名、手机号")
        search_box.fill(search_keyword)
        page.wait_for_timeout(500)

        search_btn = page.locator('button:has-text("搜 索")').last
        search_btn.click()

        try:
            page.wait_for_selector("text=无更多数据加载", state="visible", timeout=5000)
        except Exception:
            page.wait_for_timeout(3000)

        match_text = phone if phone else name
        result_rows = page.locator("li").filter(has_text=match_text)
        count = result_rows.count()
        print(f"✓ 查询结果数量: {count}")

        if count == 0:
            raise Exception("未找到对应手机号的会员")

        row = result_rows.first
        print(f"✓ 命中内容: {row.inner_text()}")
        return row

    def _enter_member_detail(self, context, row, current_page: Page):
        old_url = current_page.url

        # 先尝试点击当前会员行里的“详情”，并捕获新页面
        try:
            detail_btn = row.get_by_text("详情", exact=True).first
            with context.expect_page(timeout=5000) as new_page_info:
                detail_btn.click(force=True)
            new_page = new_page_info.value
            new_page.wait_for_load_state("domcontentloaded")
            new_page.wait_for_timeout(2000)
            print("✓ 已点击详情，进入会员页面（新页面）")
            print(f"详情页跳转前: {old_url}")
            print(f"详情页跳转后: {new_page.url}")
            return new_page
        except Exception:
            pass

        # 如果不是新开页，就按当前页跳转处理
        try:
            detail_btn = row.get_by_text("详情", exact=True).first
            detail_btn.click(force=True)
            current_page.wait_for_load_state("domcontentloaded")
            current_page.wait_for_timeout(2000)
            print("✓ 已点击详情，进入会员页面（当前页）")
            print(f"详情页跳转前: {old_url}")
            print(f"详情页跳转后: {current_page.url}")
            return current_page
        except Exception:
            pass

        # 最后兜底点整行
        try:
            row.click(force=True)
            current_page.wait_for_load_state("domcontentloaded")
            current_page.wait_for_timeout(2000)
            print("✓ 已点击会员行，尝试进入会员页面")
            print(f"详情页跳转前: {old_url}")
            print(f"详情页跳转后: {current_page.url}")
            return current_page
        except Exception as e:
            raise Exception(f"进入会员页面失败: {e}")
        
    def _open_member_card_info(self, page: Page):
        print("→ 点击会员卡信息按钮")

        # 只找真正像“按钮 / tab / 菜单项”的元素
        candidate_locators = [
            page.get_by_role("tab", name="会员卡信息"),
            page.get_by_role("button", name="会员卡信息"),
            page.get_by_role("link", name="会员卡信息"),
            page.locator(".ant-tabs-tab").filter(has_text="会员卡信息").first,
            page.locator(".ant-menu-item").filter(has_text="会员卡信息").first,
            page.locator("button").filter(has_text="会员卡信息").first,
            page.locator("a").filter(has_text="会员卡信息").first,
            page.locator("span").filter(has_text="会员卡信息").first,
        ]

        for locator in candidate_locators:
            try:
                if locator.count() > 0:
                    locator.first.wait_for(state="visible", timeout=3000)
                    locator.first.click(force=True)
                    page.wait_for_timeout(2000)
                    print("✓ 已点击会员卡信息按钮")
                    return
            except Exception:
                pass

        # 调试输出
        body_text = page.locator("body").inner_text()
        print("===== 当前页面前2000字 =====")
        print(body_text[:2000])
        print("===== 文本结束 =====")

        raise Exception("未找到真正的会员卡信息按钮")

    def _click_card_detail(self, page: Page, card_name: str):
        old_url = page.url
        print(f"→ 查找会员卡并点击对应详情: {card_name}")

        # 常见列表容器
        row_candidates = page.locator("tr, li, .ant-table-row, .ant-list-item")

        count = row_candidates.count()
        print(f"当前可匹配行数: {count}")

        target_row = None
        for i in range(count):
            row = row_candidates.nth(i)
            try:
                text = row.inner_text()
                if card_name in text:
                    target_row = row
                    print(f"✓ 已找到目标会员卡行: {text[:200]}")
                    break
            except Exception:
                pass

        if target_row is None:
            body_text = page.locator("body").inner_text()
            print("===== 当前页面前2000字 =====")
            print(body_text[:2000])
            print("===== 文本结束 =====")
            raise Exception(f"未找到会员卡名称包含“{card_name}”的记录")

        # 只点目标行里的详情
        detail_locators = [
            target_row.get_by_role("link", name="详情"),
            target_row.get_by_role("button", name="详情"),
            target_row.get_by_text("详情", exact=True),
            target_row.locator("a:has-text('详情')"),
            target_row.locator("button:has-text('详情')"),
        ]

        clicked = False
        for locator in detail_locators:
            try:
                if locator.count() > 0:
                    locator.first.click(force=True)
                    page.wait_for_timeout(2000)
                    print("✓ 已点击目标会员卡对应详情")
                    clicked = True
                    break
            except Exception:
                pass

        if not clicked:
            raise Exception(f"已找到会员卡“{card_name}”，但未找到该行里的详情按钮")

        new_url = page.url
        print(f"详情页跳转前: {old_url}")
        print(f"详情页跳转后: {new_url}")

        if new_url == old_url:
            page.wait_for_timeout(1500)

    def _click_pause_button(self, page: Page):
        candidates = ["停 卡", "停卡", "暂停", "冻结", "停卡操作"]

        # 先按按钮角色找
        for text in candidates:
            try:
                btn = page.get_by_role("button", name=text)
                if btn.count() > 0:
                    btn.first.wait_for(state="visible", timeout=2000)
                    btn.first.click(force=True)
                    page.wait_for_timeout(1500)
                    print(f"✓ 已点击{text}按钮")
                    return
            except Exception:
                pass

        # 再按文本模糊找
        for text in candidates:
            try:
                txt = page.get_by_text(text, exact=False)
                if txt.count() > 0:
                    txt.first.wait_for(state="visible", timeout=2000)
                    txt.first.click(force=True)
                    page.wait_for_timeout(1500)
                    print(f"✓ 已点击{text}按钮")
                    return
            except Exception:
                pass

        # 再兜底：找所有 button，挑包含“停”字的
        try:
            buttons = page.locator("button")
            count = buttons.count()
            for i in range(count):
                btn = buttons.nth(i)
                try:
                    text = (btn.inner_text() or "").replace(" ", "").replace("\n", "")
                    if "停卡" in text or "暂停" in text:
                        btn.click(force=True)
                        page.wait_for_timeout(1500)
                        print(f"✓ 已点击按钮: {text}")
                        return
                except Exception:
                    pass
        except Exception:
            pass

        body_text = page.locator("body").inner_text()
        print("当前页面片段：")
        print(body_text[:1200])
        raise Exception("未找到停卡按钮")

    def _fill_pause_form(self, page: Page, pause_days: int):
        filled_days = False

        for locator_fn in [
            lambda: page.get_by_role("textbox", name="暂停天数"),
            lambda: page.get_by_role("spinbutton", name="暂停天数"),
            lambda: page.locator("text=暂停天数").locator("xpath=ancestor::*[1]/following-sibling::*//input").first,
        ]:
            if filled_days:
                break
            try:
                inp = locator_fn()
                inp.wait_for(state="visible", timeout=2000)
                inp.fill(str(pause_days))
                filled_days = True
            except Exception:
                pass

        if not filled_days:
            try:
                inputs = page.locator("input")
                for i in range(inputs.count()):
                    item = inputs.nth(i)
                    try:
                        item.wait_for(state="visible", timeout=200)
                        input_type = item.get_attribute("type") or ""
                        placeholder = item.get_attribute("placeholder") or ""
                        if input_type in ("text", "number", "") and ("天" in placeholder or "暂停" in placeholder):
                            item.fill(str(pause_days))
                            filled_days = True
                            break
                    except Exception:
                        pass
            except Exception:
                pass

        if not filled_days:
            raise Exception("未找到暂停天数输入框")

        print(f"✓ 已填写暂停天数: {pause_days}")

        filled_reason = False

        for locator_fn in [
            lambda: page.get_by_role("textbox", name="暂停原因"),
            lambda: page.locator("textarea").first,
            lambda: page.locator("text=暂停原因").locator("xpath=ancestor::*[1]/following-sibling::*//textarea").first,
        ]:
            if filled_reason:
                break
            try:
                box = locator_fn()
                box.wait_for(state="visible", timeout=3000)
                box.fill("停卡")
                filled_reason = True
            except Exception:
                pass

        if not filled_reason:
            raise Exception("未找到暂停原因输入框")

        print("✓ 已填写暂停原因: 停卡")

    def _submit_pause(self, page: Page):
        for text in ["提交", "确定", "提 交", "确认"]:
            try:
                btn = page.get_by_role("button", name=text)
                if btn.count() > 0:
                    btn.last.click(force=True)
                    page.wait_for_timeout(2500)
                    print(f"✓ 已点击{text}按钮")
                    return
            except Exception:
                pass

        try:
            btn = page.locator("button").filter(has_text="提交").last
            btn.wait_for(state="visible", timeout=3000)
            btn.click(force=True)
            page.wait_for_timeout(2500)
            print("✓ 已点击提交按钮")
        except Exception as e:
            raise Exception(f"未找到提交按钮: {e}")


    def _click_modify_button(self, page: Page):
        candidates = ["修 改", "修改"]

        for text in candidates:
            try:
                btn = page.get_by_role("button", name=text)
                if btn.count() > 0:
                    btn.first.wait_for(state="visible", timeout=2000)
                    btn.first.click(force=True)
                    page.wait_for_timeout(1500)
                    print(f"✓ 已点击{text}按钮")
                    return
            except Exception:
                pass

        for text in candidates:
            try:
                txt = page.get_by_text(text, exact=False)
                if txt.count() > 0:
                    txt.first.wait_for(state="visible", timeout=2000)
                    txt.first.click(force=True)
                    page.wait_for_timeout(1500)
                    print(f"✓ 已点击{text}按钮")
                    return
            except Exception:
                pass

        body_text = page.locator("body").inner_text()
        print("当前页面片段：")
        print(body_text[:1200])
        raise Exception("未找到修改按钮")

    def _fill_delay_form(self, page: Page, delay_days: int):
        filled_days = False

        # 先优先找“有效天数”输入框
        for locator_fn in [
            lambda: page.get_by_role("textbox", name="有效天数"),
            lambda: page.get_by_role("spinbutton", name="有效天数"),
            lambda: page.locator("text=有效天数").locator("xpath=ancestor::*[1]/following-sibling::*//input").first,
        ]:
            if filled_days:
                break
            try:
                inp = locator_fn()
                inp.wait_for(state="visible", timeout=2000)
                inp.fill(str(delay_days))
                filled_days = True
            except Exception:
                pass

        # 再兜底：找 placeholder/label 含“有效天数”的 input
        if not filled_days:
            try:
                inputs = page.locator("input")
                for i in range(inputs.count()):
                    item = inputs.nth(i)
                    try:
                        item.wait_for(state="visible", timeout=200)
                        placeholder = item.get_attribute("placeholder") or ""
                        aria_label = item.get_attribute("aria-label") or ""
                        if "有效天数" in placeholder or "有效天数" in aria_label:
                            item.fill(str(delay_days))
                            filled_days = True
                            break
                    except Exception:
                        pass
            except Exception:
                pass

        # 最后兜底：如果还是没找到，就尝试可见数字输入框里第一个
        if not filled_days:
            try:
                inputs = page.locator("input")
                for i in range(inputs.count()):
                    item = inputs.nth(i)
                    try:
                        item.wait_for(state="visible", timeout=200)
                        input_type = item.get_attribute("type") or ""
                        if input_type in ("number", "text", ""):
                            item.fill(str(delay_days))
                            filled_days = True
                            print("ℹ 未精确定位到“有效天数”，已使用第一个可见输入框填写")
                            break
                    except Exception:
                        pass
            except Exception:
                pass

        if not filled_days:
            raise Exception("未找到有效天数输入框")

        print(f"✓ 已填写有效天数: {delay_days}")

        filled_reason = False

        for locator_fn in [
            lambda: page.get_by_role("textbox", name="修改原因"),
            lambda: page.locator("textarea").first,
            lambda: page.locator("text=修改原因").locator("xpath=ancestor::*[1]/following-sibling::*//textarea").first,
        ]:
            if filled_reason:
                break
            try:
                box = locator_fn()
                box.wait_for(state="visible", timeout=3000)
                box.fill("延期")
                filled_reason = True
            except Exception:
                pass

        if not filled_reason:
            raise Exception("未找到修改原因输入框")

        print("✓ 已填写修改原因: 延期")

    def _submit_delay(self, page: Page):
        for text in ["提 交", "提交", "确定", "确认"]:
            try:
                btn = page.get_by_role("button", name=text)
                if btn.count() > 0:
                    btn.last.click(force=True)
                    page.wait_for_timeout(2500)
                    print(f"✓ 已点击{text}按钮")
                    return
            except Exception:
                pass

        try:
            btn = page.locator("button").filter(has_text="提交").last
            btn.wait_for(state="visible", timeout=3000)
            btn.click(force=True)
            page.wait_for_timeout(2500)
            print("✓ 已点击提交按钮")
        except Exception as e:
            raise Exception(f"未找到延期提交按钮: {e}")
    # ─────────────────────────────────────────────
    #  公开业务方法
    # ─────────────────────────────────────────────

    def _switch_store_safe(self, page: Page, store: str) -> bool:
        print(f"→ 切换店铺: {store}")

        current_store = self._get_selected_store_text(page)
        if self._store_matches(current_store, store):
            print(f"✓ 当前已在目标店铺: {current_store}")
            return True

        page.locator(".ant-select").first.locator(".ant-select-selector").click()
        page.wait_for_selector(
            ".ant-select-dropdown:not([style*='display: none'])",
            timeout=5000,
        )
        page.wait_for_timeout(1000)

        dropdown = page.locator(".ant-select-dropdown:not([style*='display: none'])")
        options = dropdown.locator(".ant-select-item-option, .rc-virtual-list-holder-inner > div")
        option_count = options.count()
        matched = False

        for i in range(option_count):
            option = options.nth(i)
            try:
                option_text = option.inner_text().strip()
            except Exception:
                continue

            if not self._store_matches(option_text, store):
                continue

            option.click(force=True)
            matched = True
            break

        if not matched:
            raise Exception(f"未找到匹配店铺，下拉项与目标不一致: {store}")

        page.locator('button:has-text("搜 索")').first.click()
        page.wait_for_timeout(2000)

        selected_store = self._get_selected_store_text(page)
        if not self._store_matches(selected_store, store):
            raise Exception(f"切换后校验失败，当前店铺为: {selected_store or 'EMPTY'}")

        print(f"✓ 店铺切换完成: {selected_store}")
        return True

    def create_member_and_bind_card(self, store: str, name: str, phone: str, card_type: str, amount):
        """新建会员并绑卡（或已有会员直接绑卡）"""
        p, context, page = self._get_context_and_page()

        try:
            print("=" * 60)
            print("开始执行自动录入")
            print("=" * 60)

            page.goto("https://www.iwod.cn/admin/membermanage")
            page.wait_for_load_state("networkidle")
            print("✓ 页面加载完成")

            if store and not self._switch_store_safe(page, store):
                raise Exception(f"Store switch failed: {store}")

            # 查询会员（手机号或姓名均可）
            search_keyword = phone if phone else name
            print(f"\n→ 查询会员: {search_keyword}")
            search_box = page.get_by_placeholder("搜索会员名、手机号")
            search_box.fill(search_keyword)
            page.wait_for_timeout(500)

            page.locator('button:has-text("搜 索")').last.click()

            try:
                page.wait_for_selector("text=无更多数据加载", state="visible", timeout=5000)
            except Exception:
                page.wait_for_timeout(3000)

            # 判断会员是否存在
            # 无电话时用姓名搜索；找不到则跳过（不新建）
            match_text = phone if phone else name
            list_items = page.locator("li").filter(has_text=match_text)
            exists = False

            try:
                count = list_items.count()
                print(f"查询结果数量: {count}")
                if count > 0:
                    first_item_text = list_items.first.inner_text()
                    print(f"命中内容: {first_item_text}")
                    check = phone if phone else name
                    if check and check in first_item_text:
                        exists = True
                        print("老会员 → 绑卡")
                    else:
                        print("新会员 → 添加")
                else:
                    print("新会员 → 添加")
            except Exception as e:
                print(f"查询出错, 默认新会员: {e}")
                exists = False

            # 分支逻辑
            if exists:
                bind_btn = page.get_by_role("button", name="会员绑卡")
                bind_btn.wait_for(state="visible", timeout=5000)
                bind_btn.click()
                page.wait_for_timeout(3000)
            elif not phone:
                # 无电话且未找到会员 → 跳过，不新建
                print(f"ℹ 无电话且未找到会员 [{name}]，跳过录入")
                return f"未找到会员 [{name}]，无电话无法新建，已跳过"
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

            # 绑卡流程 - 选择绑定会员（用电话或姓名均可）
            try:
                box = page.get_by_role("combobox", name="* 绑定会员")
                box.wait_for(state="visible", timeout=10000)
                box.click()
                bind_keyword = phone if phone else name
                box.fill(bind_keyword)
                page.wait_for_timeout(1000)

                option = (
                    page.locator(".ant-select-dropdown:not([style*='display: none'])")
                    .locator(f"div:has-text('{bind_keyword}')")
                    .first
                )
                option.wait_for(state="visible", timeout=5000)
                option.click(force=True)
                print("✓ 已选择绑定会员")
            except Exception as e:
                print(f"会员可能已自动选中 / 绑定会员选择异常: {e}")

            # 选择会员卡类型
            card_box = page.get_by_role("combobox", name="* 会员卡类型")
            card_box.wait_for(state="visible", timeout=10000)
            page.wait_for_timeout(1000)
            card_box.click()
            card_box.fill(card_type)
            page.wait_for_timeout(1500)
            # 只在下拉框中选，避免匹配到页面其他文字
            dropdown = page.locator(".ant-select-dropdown:not([style*='display: none'])")
            card_option = dropdown.locator(f"div:has-text('{card_type}')").first
            card_option.wait_for(state="visible", timeout=8000)
            card_option.click(force=True)
            print("✓ 已选择卡类型")

            # 支付方式选"其他"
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

            # 填写售价
            try:
                price_box = (
                    page.locator("label:has-text('售价')")
                    .locator("xpath=..")
                    .locator("input")
                    .first
                )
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

            # 滚动到底部并提交
            page.mouse.wheel(0, 3000)
            page.wait_for_timeout(800)
            page.mouse.wheel(0, 3000)
            page.wait_for_timeout(800)
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.wait_for_timeout(1200)

            save_btn = page.locator('button:has-text("保 存")').last
            save_btn.wait_for(state="visible", timeout=5000)
            save_btn.click(force=True)
            print("✓ 已点击保存按钮")
            page.wait_for_timeout(3000)

            body_text = page.locator("body").inner_text()
            print("提交后页面片段：")
            print(body_text[:1000])

            if any(kw in body_text for kw in ["请选择", "必填", "请输入", "错误"]):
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
        store: str,
        phone: str,
        pause_days: int,
        card_name: str,
        name: Optional[str] = None,
    ):
        """停卡操作"""
        p, context, page = self._get_context_and_page()

        try:
            print("=" * 60)
            print("开始执行停卡操作")
            print("=" * 60)

            page.goto("https://www.iwod.cn/admin/membermanage")
            page.wait_for_load_state("networkidle")
            print("✓ 已进入系统")

            if store and not self._switch_store_safe(page, store):
                raise Exception(f"Store switch failed: {store}")

            member_row = self._search_member(page, phone)
            page = self._enter_member_detail(context, member_row, page)
            page.wait_for_timeout(1500)

            self._open_member_card_info(page)
            self._click_card_detail(page, card_name)
            self._click_pause_button(page)
            self._fill_pause_form(page, pause_days)
            self._submit_pause(page)

            body_text = page.locator("body").inner_text()
            if "成功" in body_text:
                print("✓ 检测到成功提示")
            else:
                print("ℹ 未检测到明确成功提示，请后台核对是否停卡成功")

        except Exception as e:
            print(f"✗ 停卡失败: {e}")
            raise
        finally:
            context.close()
            p.stop()

    def delay_card(
        self,
        store: str,
        phone: str,
        delay_days: int,
        card_name: str,
        name: Optional[str] = None,
    ):
        """会员卡延期"""
        p, context, page = self._get_context_and_page()

        try:
            print("=" * 60)
            print("开始执行延期操作")
            print("=" * 60)

            page.goto("https://www.iwod.cn/admin/membermanage")
            page.wait_for_load_state("networkidle")
            print("✓ 已进入系统")

            if store and not self._switch_store_safe(page, store):
                raise Exception(f"Store switch failed: {store}")

            member_row = self._search_member(page, phone)
            page = self._enter_member_detail(context, member_row, page)
            page.wait_for_timeout(1500)

            self._open_member_card_info(page)
            self._click_card_detail(page, card_name)

            # 已进入卡详情页后，点击修改
            self._click_modify_button(page)

            # 填写延期天数 + 修改原因
            self._fill_delay_form(page, delay_days)

            # 提交
            self._submit_delay(page)

            body_text = page.locator("body").inner_text()
            if "成功" in body_text:
                print("✓ 检测到成功提示")
            else:
                print("ℹ 未检测到明确成功提示，请后台核对是否延期成功")

        except Exception as e:
            print(f"✗ 延期失败: {e}")
            raise
        finally:
            context.close()
            p.stop()

    def verify_card_enrollment(
        self,
        store: str,
        phone: str,
        name: str,
        card_name: str,
    ) -> dict:
        """
        录入后验证：进入会员管理，搜索会员，进入详情，检查会员卡信息中是否出现目标卡名。
        返回 {"success": bool, "message": str, "cards_found": list[str]}
        """
        p, context, page = self._get_context_and_page()
        try:
            print("=" * 60)
            print("开始验证录入结果")
            print("=" * 60)

            page.goto("https://www.iwod.cn/admin/membermanage")
            page.wait_for_load_state("networkidle")

            if store:
                self._switch_store_safe(page, store)

            member_row = self._search_member(page, phone, name)
            detail_page = self._enter_member_detail(context, member_row, page)
            detail_page.wait_for_timeout(1500)

            self._open_member_card_info(detail_page)
            detail_page.wait_for_timeout(2000)

            body_text = detail_page.locator("body").inner_text()

            # 提取页面中所有卡名（简单扫描含"卡"字的行）
            cards_found = []
            for line in body_text.splitlines():
                line = line.strip()
                if line and ("卡" in line or "次" in line) and len(line) < 40:
                    cards_found.append(line)

            # 判断目标卡是否出现
            found = any(card_name in line for line in body_text.splitlines())
            if found:
                msg = f"✓ 验证成功：会员 [{name or phone}] 的 [{card_name}] 已出现在会员卡信息中"
                print(msg)
                return {"success": True, "message": msg, "cards_found": cards_found[:10]}
            else:
                msg = f"✗ 验证失败：未在会员卡信息中找到 [{card_name}]，请手动核查"
                print(msg)
                print("页面前2000字：")
                print(body_text[:2000])
                return {"success": False, "message": msg, "cards_found": cards_found[:10]}

        except Exception as e:
            msg = f"✗ 验证异常: {e}"
            print(msg)
            return {"success": False, "message": msg, "cards_found": []}
        finally:
            context.close()
            p.stop()


if __name__ == "__main__":
    service = IWODService(headless=False)

    service.delay_card(
        store="LATTE 运动艺术空间",
        phone="13800138000",
        delay_days=30,
        card_name="常规30次",
        name="测试一号",
    )
