import platform as os_platform
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from app.config import Settings, get_settings


NOISE_TITLE_MARKERS = (
    "站点地图",
    "抖音电脑版",
    "热门：抖音",
    "热门:抖音",
    "热门：",
    "热门:",
)
NOISE_TEXT_MARKERS = (
    "站点地图",
    "Baiduspider",
    "抖音电脑版",
)
DOMAIN_TERMS = (
    "减脂",
    "体态",
    "力量",
    "训练",
    "健身",
    "女生",
    "女性",
    "练背",
    "显瘦",
    "咖啡",
    "轻食",
    "恢复",
    "饮品",
    "高蛋白",
    "低卡",
    "午餐",
    "晚餐",
    "早餐",
)
BUSINESS_LINE_TERM_MAP = {
    "fitness": (
        "健身",
        "减脂",
        "体态",
        "力量",
        "训练",
        "女性",
        "女生",
        "练背",
        "显瘦",
        "马甲线",
        "燃脂",
        "塑形",
        "私教",
        "健身房",
        "体脂",
    ),
    "coffee_food": (
        "咖啡",
        "拿铁",
        "美式",
        "轻食",
        "低卡",
        "高蛋白",
        "沙拉",
        "早餐",
        "午餐",
        "晚餐",
        "恢复",
        "饮品",
        "减脂餐",
        "套餐",
    ),
}
LATEST_FEED_SEED_KEYWORDS = {
    "douyin": {
        "fitness": ("健身", "减脂", "女生健身", "体态改善", "练背显瘦"),
        "coffee_food": ("咖啡", "轻食", "高蛋白", "低卡午餐", "恢复饮品"),
    }
}
LATEST_LABELS = {"latest", "最新内容", "recommended", "feed"}


@dataclass
class WorkerJob:
    id: int
    platform: str
    business_line: str
    source_type: str
    keyword: str
    max_items: int
    extra: dict[str, Any] = field(default_factory=dict)


class CrawlWorker:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.server_url = self.settings.crawl_server_base_url.rstrip("/")
        self.worker_name = self.settings.crawl_worker_name
        self.worker_token = self.settings.crawl_worker_token
        self.platform_filter = [
            item.strip() for item in self.settings.crawl_platform_filter.split(",") if item.strip()
        ]

    def poll_once(self) -> bool:
        job = self._claim_next_job()
        if job is None:
            return False

        try:
            items, summary = self._run_job(job)
            self._complete_job(job.id, items, summary)
        except Exception as exc:  # noqa: BLE001
            self._safe_fail_job(job.id, str(exc))
        return True

    def run_forever(self) -> None:
        while True:
            try:
                worked = self.poll_once()
            except Exception as exc:  # noqa: BLE001
                print(f"[worker] unexpected poll error: {exc}")
                worked = False
            if not worked:
                time.sleep(self.settings.crawl_poll_interval_seconds)

    def _claim_next_job(self) -> WorkerJob | None:
        payload = {
            "worker_name": self.worker_name,
            "worker_token": self.worker_token,
            "platform_filter": self.platform_filter,
        }
        try:
            with httpx.Client(timeout=30) as client:
                response = client.post(f"{self.server_url}/api/crawl/worker/next", json=payload)
                response.raise_for_status()
                data = response.json().get("job")
                if not data:
                    return None
                return WorkerJob(
                    id=data["id"],
                    platform=data["platform"],
                    business_line=data["business_line"],
                    source_type=data["source_type"],
                    keyword=data["keyword"],
                    max_items=data["max_items"],
                    extra=data.get("extra", {}),
                )
        except httpx.HTTPError as exc:
            print(f"[worker] claim request failed: {exc}")
            return None

    def _complete_job(self, job_id: int, items: list[dict[str, Any]], summary: dict[str, Any]) -> None:
        payload = {
            "worker_name": self.worker_name,
            "worker_token": self.worker_token,
            "items": items,
            "summary": summary,
        }
        with httpx.Client(timeout=60) as client:
            response = client.post(f"{self.server_url}/api/crawl/worker/jobs/{job_id}/complete", json=payload)
            response.raise_for_status()

    def _fail_job(self, job_id: int, error_message: str) -> None:
        payload = {
            "worker_name": self.worker_name,
            "worker_token": self.worker_token,
            "error_message": error_message,
        }
        with httpx.Client(timeout=30) as client:
            response = client.post(f"{self.server_url}/api/crawl/worker/jobs/{job_id}/fail", json=payload)
            response.raise_for_status()

    def _safe_fail_job(self, job_id: int, error_message: str) -> None:
        try:
            self._fail_job(job_id, error_message)
        except httpx.HTTPError as exc:
            print(f"[worker] fail callback failed for job {job_id}: {exc}")

    def _run_job(self, job: WorkerJob) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        if job.source_type == "keyword_search":
            items = self._collect_keyword_search(job.platform, job.keyword, job.max_items)
        elif job.source_type == "latest_feed":
            items = self._collect_latest_feed(job.platform, job.max_items, job.business_line)
        elif job.source_type == "topic_rank":
            items = self._collect_topic_rank(job.platform, job.keyword, job.max_items)
        elif job.source_type == "account_watch":
            items = self._collect_account_watch(job.platform, job.extra, job.max_items)
        else:
            raise ValueError(f"unsupported source type: {job.source_type}")
        return items, {
            "keyword": job.keyword,
            "platform": job.platform,
            "source_type": job.source_type,
            "captured": len(items),
        }

    def _collect_keyword_search(self, platform: str, keyword: str, max_items: int) -> list[dict[str, Any]]:
        if platform == "xiaohongshu":
            url = f"https://www.xiaohongshu.com/search_result?keyword={quote(keyword)}&source=web_explore_feed"
            selector = "a[href*='/explore/'], a[href*='/discovery/item/']"
            return self._collect_content_cards(
                platform,
                url,
                selector,
                keyword,
                max_items,
                source_type="keyword_search",
                require_keyword_match=True,
            )
        if platform == "douyin":
            url = f"https://www.douyin.com/search/{quote(keyword)}?type=general"
            selectors = [
                "[data-e2e-vid]",
                "[href*='/video/']",
                "[data-e2e='feed-active-video']",
            ]
            return self._collect_content_cards(
                platform,
                url,
                selectors,
                keyword,
                max_items,
                source_type="keyword_search",
                require_keyword_match=True,
            )
        raise ValueError(f"unsupported platform: {platform}")

    def _collect_latest_feed(self, platform: str, max_items: int, business_line: str = "") -> list[dict[str, Any]]:
        if platform == "xiaohongshu":
            return self._collect_content_cards(
                platform,
                "https://www.xiaohongshu.com/explore",
                "a[href*='/explore/'], a[href*='/discovery/item/']",
                "最新内容",
                max_items,
                source_type="latest_feed",
                business_line=business_line,
            )
        if platform == "douyin":
            try:
                items = self._collect_content_cards(
                    platform,
                    "https://www.douyin.com/jingxuan",
                    [
                        "div[href*='/video/'].waterfall-videoCardContainer",
                        "div[class*='waterfall-videoCardContainer'][href*='/video/']",
                        "div[class*='jingxuanVideoCard'][href*='/video/']",
                        "[href*='/video/']",
                    ],
                    "最新内容",
                    max_items,
                    source_type="latest_feed",
                    business_line=business_line,
                )
            except RuntimeError:
                items = []
            if len(items) < max_items:
                items = self._backfill_douyin_latest_feed(items, max_items, business_line)
            return items
        raise ValueError(f"unsupported platform: {platform}")

    def _backfill_douyin_latest_feed(
        self,
        existing_items: list[dict[str, Any]],
        max_items: int,
        business_line: str,
    ) -> list[dict[str, Any]]:
        merged = list(existing_items)
        seen_urls = {
            (item.get("url") or "").strip()
            for item in merged
            if (item.get("url") or "").strip()
        }
        for seed_keyword in self._latest_feed_seed_keywords("douyin", business_line):
            if len(merged) >= max_items:
                break
            try:
                seeded_items = self._collect_content_cards(
                    "douyin",
                    f"https://www.douyin.com/search/{quote(seed_keyword)}?type=general",
                    ["[data-e2e-vid]", "[href*='/video/']", "[data-e2e='feed-active-video']"],
                    seed_keyword,
                    max_items,
                    source_type="latest_feed",
                    require_keyword_match=True,
                    business_line=business_line,
                )
            except RuntimeError:
                continue

            for item in seeded_items:
                url_value = (item.get("url") or "").strip()
                if not url_value or url_value in seen_urls:
                    continue
                raw_payload = dict(item.get("raw_payload") or {})
                raw_payload["latest_feed_seed_keyword"] = seed_keyword
                item["raw_payload"] = raw_payload
                seen_urls.add(url_value)
                merged.append(item)
                if len(merged) >= max_items:
                    break
        return merged[:max_items]

    def _collect_account_watch(self, platform: str, extra: dict[str, Any], max_items: int) -> list[dict[str, Any]]:
        url = extra.get("account_url", "").strip()
        if not url:
            raise RuntimeError("account_watch job missing account_url")
        if self._is_placeholder_account_url(url):
            raise RuntimeError("account_watch placeholder URL skipped; please save a real profile URL first.")

        keyword = extra.get("account_name", "account")
        if platform == "xiaohongshu":
            selectors: str | list[str] = "a[href*='/explore/'], a[href*='/discovery/item/']"
        elif platform == "douyin":
            selectors = [
                "[data-e2e='user-post-list'] a[href*='/video/']",
                "[data-e2e='user-post-list-item'] a[href*='/video/']",
                "a[href*='/video/']",
            ]
        else:
            raise ValueError(f"unsupported platform: {platform}")

        return self._collect_content_cards(
            platform,
            url,
            selectors,
            keyword,
            max_items,
            source_type="account_watch",
        )

    def _collect_topic_rank(self, platform: str, keyword: str, max_items: int) -> list[dict[str, Any]]:
        if platform == "xiaohongshu":
            return self._collect_topic_cards(
                platform,
                f"https://www.xiaohongshu.com/search_result?keyword={quote(keyword)}",
                "a[href*='search_result'], a[href*='keyword'], section a",
                keyword,
                max_items,
                require_keyword_match=True,
            )
        if platform == "douyin":
            return self._collect_douyin_search_topic_cards(keyword, max_items)
        raise ValueError(f"unsupported platform: {platform}")

    def _collect_douyin_search_topic_cards(self, keyword: str, max_items: int) -> list[dict[str, Any]]:
        candidates = self._fetch_candidates(
            "douyin",
            f"https://www.douyin.com/search/{quote(keyword)}?type=general",
            ["[data-e2e-vid]", "[href*='/video/']", "[data-e2e='feed-active-video']"],
        )
        keyword_tokens = self._keyword_tokens(keyword)
        items: list[dict[str, Any]] = []
        seen_titles: set[str] = set()

        for source_rank, item in enumerate(candidates, start=1):
            if len(items) >= max_items:
                break

            text_value = self._clean_text(item.get("text", ""))
            if not text_value:
                continue

            lines = self._extract_lines(text_value)
            title = self._extract_title(lines, keyword)
            if not title or title in seen_titles or self._looks_like_noise_title(title):
                continue
            if not self._matches_keyword(f"{title}\n{text_value}", keyword_tokens):
                continue

            url_value = self._normalize_url(item.get("href", ""))
            if self._is_low_quality_topic(title, text_value, url_value):
                continue

            seen_titles.add(title)
            items.append(
                {
                    "item_type": "topic_snapshot",
                    "title": title[:255],
                    "author": "",
                    "url": url_value,
                    "cover_img": "",
                    "likes": 0,
                    "comments": 0,
                    "category": "topic_idea",
                    "rank_index": len(items) + 1,
                    "source_page": "search_general",
                    "raw_payload": {
                        "source_rank": source_rank,
                        "source_text": text_value[:2000],
                        "keyword": keyword,
                        "platform": "douyin",
                    },
                }
            )

        if not items:
            raise RuntimeError("douyin topic_rank returned no clean items. Check login state or selector.")
        return items

    def _collect_content_cards(
        self,
        platform: str,
        url: str,
        selector: str | list[str],
        keyword: str,
        max_items: int,
        source_type: str,
        require_keyword_match: bool = False,
        business_line: str = "",
    ) -> list[dict[str, Any]]:
        candidates = self._fetch_candidates(platform, url, selector)
        keyword_tokens = self._keyword_tokens(keyword) if require_keyword_match else []
        items: list[dict[str, Any]] = []
        seen_urls: set[str] = set()

        for source_rank, item in enumerate(candidates, start=1):
            if len(items) >= max_items:
                break

            text = self._clean_text(item.get("text", ""))
            if not text:
                continue

            lines = self._extract_lines(text)
            title = self._extract_title(lines, keyword)
            if not title or self._looks_like_noise_title(title):
                continue
            if self._is_keyword_placeholder_title(title, keyword):
                continue

            if require_keyword_match and not self._matches_keyword(f"{title}\n{text}", keyword_tokens):
                continue

            url_value = self._normalize_url(item.get("href", ""))
            if not url_value or url_value in seen_urls:
                continue

            if self._is_low_quality_item(platform, source_type, title, text, url_value, business_line):
                continue

            author = self._extract_author(lines)
            likes = self._extract_metric(text, ("赞", "点赞", "like"))
            comments = self._extract_metric(text, ("评论", "comment"))

            seen_urls.add(url_value)
            items.append(
                {
                    "item_type": "viral_item",
                    "title": title[:255],
                    "author": author[:100],
                    "url": url_value,
                    "cover_img": item.get("img", ""),
                    "likes": likes,
                    "comments": comments,
                    "category": "未分类",
                    "rank_index": len(items) + 1,
                    "source_page": source_type,
                    "raw_payload": {
                        "source_rank": source_rank,
                        "keyword": keyword,
                        "source_text": text[:4000],
                        "business_line": business_line,
                    },
                }
            )

        if not items:
            raise RuntimeError(f"{platform} {source_type} returned no clean items. Check login state or selector.")
        return items

    def _collect_douyin_hot_filtered(self, keyword: str, max_items: int, source_type: str) -> list[dict[str, Any]]:
        keyword_tokens = self._keyword_tokens(keyword)
        candidates = self._fetch_candidates(
            "douyin",
            "https://www.douyin.com/hot",
            ["a[href*='/video/']", "a[href*='/hot/']"],
        )
        items: list[dict[str, Any]] = []
        seen_urls: set[str] = set()

        for source_rank, item in enumerate(candidates, start=1):
            if len(items) >= max_items:
                break

            text = self._clean_text(item.get("text", ""))
            if not text:
                continue

            lines = self._extract_lines(text)
            title = self._extract_title(lines, keyword)
            if not title or self._looks_like_noise_title(title):
                continue
            if self._is_keyword_placeholder_title(title, keyword):
                continue

            if keyword_tokens and not self._matches_keyword(f"{title}\n{text}", keyword_tokens):
                continue

            url_value = self._normalize_url(item.get("href", ""))
            if not url_value or url_value in seen_urls:
                continue
            if self._is_low_quality_item("douyin", source_type, title, text, url_value):
                continue

            seen_urls.add(url_value)
            items.append(
                {
                    "item_type": "viral_item",
                    "title": title[:255],
                    "author": self._extract_author(lines)[:100],
                    "url": url_value,
                    "cover_img": item.get("img", ""),
                    "likes": self._extract_metric(text, ("赞", "点赞", "like")),
                    "comments": self._extract_metric(text, ("评论", "comment")),
                    "category": "未分类",
                    "rank_index": len(items) + 1,
                    "source_page": source_type,
                    "raw_payload": {
                        "source_rank": source_rank,
                        "keyword": keyword,
                        "source_text": text[:4000],
                        "fallback": "douyin_hot",
                    },
                }
            )

        if not items:
            raise RuntimeError("douyin fallback returned no clean items.")
        return items

    def _collect_topic_cards(
        self,
        platform: str,
        url: str,
        selector: str | list[str],
        keyword: str,
        max_items: int,
        require_keyword_match: bool = False,
    ) -> list[dict[str, Any]]:
        candidates = self._fetch_candidates(platform, url, selector)
        keyword_tokens = self._keyword_tokens(keyword) if require_keyword_match else []
        items: list[dict[str, Any]] = []
        seen_titles: set[str] = set()

        for source_rank, item in enumerate(candidates, start=1):
            if len(items) >= max_items:
                break

            text = self._clean_text(item.get("text", ""))
            if not text:
                continue

            lines = self._extract_lines(text)
            title = self._extract_title(lines, keyword)
            if not title or title in seen_titles or self._looks_like_noise_title(title):
                continue

            if require_keyword_match and not self._matches_keyword(f"{title}\n{text}", keyword_tokens):
                continue

            url_value = self._normalize_url(item.get("href", ""))
            if self._is_low_quality_topic(title, text, url_value):
                continue

            seen_titles.add(title)
            items.append(
                {
                    "item_type": "topic_snapshot",
                    "title": title[:255],
                    "author": "",
                    "url": url_value,
                    "cover_img": "",
                    "likes": 0,
                    "comments": 0,
                    "category": "话题榜",
                    "rank_index": len(items) + 1,
                    "source_page": "topic_rank",
                    "raw_payload": {
                        "source_rank": source_rank,
                        "source_text": text[:2000],
                        "keyword": keyword,
                        "platform": platform,
                    },
                }
            )

        if not items:
            raise RuntimeError(f"{platform} topic_rank returned no clean items. Check login state or selector.")
        return items

    def _fetch_candidates(self, platform: str, url: str, selector: str | list[str]) -> list[dict[str, Any]]:
        profile_dir = self.settings.resolved_crawl_profile_root / platform
        profile_dir.mkdir(parents=True, exist_ok=True)

        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("playwright is not installed in this environment") from exc

        selectors = selector if isinstance(selector, list) else [selector]

        with sync_playwright() as playwright:
            launch_profile_dir = self._prepare_launch_profile(platform, profile_dir)
            try:
                launch_kwargs: dict[str, Any] = {
                    "user_data_dir": str(launch_profile_dir),
                    "headless": self.settings.crawl_headless,
                    "viewport": {"width": 1440, "height": 960},
                    "user_agent": (
                        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/135.0.0.0 Safari/537.36"
                    ),
                    "locale": "zh-CN",
                    "timezone_id": "Asia/Shanghai",
                    "args": ["--disable-blink-features=AutomationControlled"],
                }
                if platform == "douyin" and os_platform.system() == "Darwin":
                    launch_kwargs["channel"] = "chrome"

                last_exc: Exception | None = None
                self._cleanup_profile_processes(launch_profile_dir)
                for attempt in range(3):
                    context = None
                    try:
                        context = playwright.chromium.launch_persistent_context(**launch_kwargs)
                        page = context.pages[0] if context.pages else context.new_page()
                        page.add_init_script(
                            """
                            Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
                            Object.defineProperty(navigator, 'language', {get: () => 'zh-CN'});
                            Object.defineProperty(navigator, 'languages', {get: () => ['zh-CN','zh','en-US','en']});
                            Object.defineProperty(navigator, 'platform', {get: () => 'MacIntel'});
                            """
                        )
                        page.goto(url, wait_until="domcontentloaded", timeout=60000)
                        try:
                            page.wait_for_load_state("networkidle", timeout=8000)
                        except Exception:  # noqa: BLE001
                            pass
                        page.wait_for_timeout(4000)
                        for _ in range(5):
                            page.mouse.wheel(0, 2400)
                            page.wait_for_timeout(1200)

                        title = page.title()
                        if platform == "douyin":
                            body_text = page.locator("body").inner_text()[:1600]
                            self._raise_if_douyin_page_blocked(page.url, title, body_text)

                        all_candidates: list[dict[str, Any]] = []
                        for current_selector in selectors:
                            candidates = page.evaluate(
                                """
                                ({ selector }) => {
                                    const dedupe = new Set();
                                    const cardSelectors = [
                                        "[data-e2e='search-video-item']",
                                        "[data-e2e='search-card']",
                                        "[data-e2e='search-result-container']",
                                        "[data-e2e='recommend-list-item-container']",
                                        "[data-e2e='feed-active-video']",
                                        ".waterfall-videoCardContainer",
                                        ".jingxuanVideoCard",
                                        "#sliderVideo",
                                        "[data-e2e='user-post-list-item']",
                                        "[data-e2e='user-post-list']",
                                        "article",
                                        "section",
                                        "li",
                                    ];

                                    return Array.from(document.querySelectorAll(selector)).map((node) => {
                                        let href = node.href || node.getAttribute('href') || '';
                                        if (!href) {
                                            const innerLink = node.querySelector('[href]');
                                            href = innerLink?.href || innerLink?.getAttribute('href') || '';
                                        }
                                        if (!href) {
                                            const videoId = node.getAttribute('data-e2e-vid') || '';
                                            if (videoId) {
                                                href = `https://www.douyin.com/video/${videoId}`;
                                            }
                                        }
                                        if (!href) return null;
                                        if (dedupe.has(href)) return null;
                                        dedupe.add(href);

                                        let container = null;
                                        for (const cardSelector of cardSelectors) {
                                            container = node.closest(cardSelector);
                                            if (container) break;
                                        }
                                        container = container || node.parentElement || node;
                                        let text = (container.innerText || node.innerText || node.textContent || '').trim();
                                        if (text.length > 1400) {
                                            text = (node.innerText || node.textContent || '').trim();
                                        }
                                        const image = container.querySelector('img') || node.querySelector('img');
                                        return {
                                            href,
                                            text,
                                            img: image ? (image.src || image.getAttribute('src') || '') : '',
                                        };
                                    }).filter(Boolean);
                                }
                                """,
                                {"selector": current_selector},
                            )
                            if candidates:
                                all_candidates.extend(candidates)

                        if all_candidates:
                            deduped: list[dict[str, Any]] = []
                            seen = set()
                            for item in all_candidates:
                                key = item.get("href") or item.get("text") or ""
                                if not key or key in seen:
                                    continue
                                seen.add(key)
                                deduped.append(item)
                            return deduped

                        body_text = page.locator("body").inner_text()[:1200]
                        raise RuntimeError(
                            f"{platform} selector returned no candidates on {page.url}. "
                            f"title={title!r} body={body_text!r}"
                        )
                    except Exception as exc:  # noqa: BLE001
                        last_exc = exc
                        if "ProcessSingleton" in str(exc) and attempt < 2:
                            self._cleanup_profile_processes(launch_profile_dir)
                            time.sleep(3 * (attempt + 1))
                            continue
                        raise
                    finally:
                        if context is not None:
                            context.close()
                        self._cleanup_profile_processes(launch_profile_dir)

                if last_exc is not None:
                    raise last_exc
                raise RuntimeError(f"{platform} failed to launch browser context.")
            finally:
                self._cleanup_temp_profile(launch_profile_dir, profile_dir)

    @staticmethod
    def _raise_if_douyin_page_blocked(url: str, title: str, body_text: str) -> None:
        body = (body_text or "").strip()
        if "验证码中间页" in title or "验证码中间页" in body:
            raise RuntimeError(f"douyin verification page encountered at {url}")
        if "验证码登录" in body and "获取验证码" in body and "登录" in body:
            raise RuntimeError(f"douyin login wall encountered at {url}")

    def _prepare_launch_profile(self, platform: str, profile_dir: Path) -> Path:
        if platform != "douyin":
            return profile_dir

        clone_root = Path(tempfile.mkdtemp(prefix="latte_douyin_profile_"))
        if profile_dir.exists():
            self._copy_profile_tree(profile_dir, clone_root)
        return clone_root

    def _copy_profile_tree(self, source: Path, target: Path) -> None:
        def should_skip(name: str) -> bool:
            lowered = name.lower()
            return (
                "singleton" in lowered
                or lowered in {"lockfile", "parentlock"}
                or name in {"Crashpad", "GrShaderCache", "ShaderCache", "GraphiteDawnCache"}
            )

        for item in source.iterdir():
            if should_skip(item.name):
                continue
            destination = target / item.name
            try:
                if item.is_dir():
                    shutil.copytree(item, destination, dirs_exist_ok=True)
                else:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(item, destination)
            except PermissionError:
                continue
            except OSError:
                continue

    @staticmethod
    def _cleanup_temp_profile(launch_profile_dir: Path, source_profile_dir: Path) -> None:
        if launch_profile_dir == source_profile_dir:
            return
        shutil.rmtree(launch_profile_dir, ignore_errors=True)

    @staticmethod
    def _clean_text(text: str) -> str:
        return re.sub(r"\s+", " ", (text or "").replace("\xa0", " ")).strip()

    @staticmethod
    def _extract_lines(text: str) -> list[str]:
        compact = text.replace("\r", "\n")
        raw_lines = re.split(r"\n+", compact)
        if len(raw_lines) <= 1:
            raw_lines = re.split(r"\s{2,}", compact)
        lines = []
        for line in raw_lines:
            normalized = re.sub(r"\s+", " ", line).strip()
            if normalized:
                lines.append(normalized)
        return lines

    @classmethod
    def _extract_title(cls, lines: list[str], keyword: str) -> str:
        for line in lines:
            if cls._skip_title_candidate(line):
                continue
            return line
        fallback = keyword.strip()
        if fallback and not cls._skip_title_candidate(fallback):
            return fallback
        return ""

    @classmethod
    def _extract_author(cls, lines: list[str]) -> str:
        for line in reversed(lines):
            candidate = line.strip()
            if not candidate or len(candidate) > 30:
                continue
            if cls._skip_meta_line(candidate):
                continue
            return candidate
        return ""

    @staticmethod
    def _extract_metric(text: str, labels: tuple[str, ...]) -> int:
        compact = text.replace(",", "").replace("，", "")
        for label in labels:
            pattern = (
                rf"(\d+(?:\.\d+)?)\s*([万wWkK]?)\s*{re.escape(label)}|"
                rf"{re.escape(label)}\s*(\d+(?:\.\d+)?)([万wWkK]?)"
            )
            match = re.search(pattern, compact, re.IGNORECASE)
            if not match:
                continue
            number = match.group(1) or match.group(3)
            unit = match.group(2) or match.group(4) or ""
            value = float(number)
            if unit.lower() in {"w", "万"}:
                value *= 10000
            if unit.lower() == "k":
                value *= 1000
            return int(value)
        return 0

    @staticmethod
    def _normalize_url(url: str) -> str:
        if url.startswith("//"):
            return f"https:{url}"
        return url

    @staticmethod
    def _is_placeholder_account_url(url: str) -> bool:
        lowered = url.lower()
        return any(marker in lowered for marker in ("demo", "example.com", "/sample"))

    @classmethod
    def _keyword_tokens(cls, keyword: str) -> list[str]:
        normalized = re.sub(r"\s+", "", keyword or "").strip()
        if not normalized or normalized.lower() in LATEST_LABELS:
            return []

        tokens: list[str] = [normalized]
        for chunk in re.split(r"[\s/、,，+]+", keyword):
            chunk = chunk.strip()
            if len(chunk) >= 2:
                tokens.append(chunk)
        for term in DOMAIN_TERMS:
            if term in normalized:
                tokens.append(term)

        deduped: list[str] = []
        seen: set[str] = set()
        for token in tokens:
            if token not in seen:
                seen.add(token)
                deduped.append(token)
        return deduped

    @classmethod
    def _business_line_terms(cls, business_line: str) -> tuple[str, ...]:
        terms = BUSINESS_LINE_TERM_MAP.get((business_line or "").strip(), ())
        return terms or DOMAIN_TERMS

    @classmethod
    def _latest_feed_seed_keywords(cls, platform: str, business_line: str) -> tuple[str, ...]:
        platform_map = LATEST_FEED_SEED_KEYWORDS.get(platform, {})
        keywords = platform_map.get((business_line or "").strip(), ())
        return keywords or tuple(cls._business_line_terms(business_line)[:4])

    @staticmethod
    def _matches_keyword(text: str, keyword_tokens: list[str]) -> bool:
        if not keyword_tokens:
            return True
        compact = re.sub(r"\s+", "", text)
        return any(token in compact for token in keyword_tokens if len(token) >= 2)

    @classmethod
    def _skip_title_candidate(cls, line: str) -> bool:
        candidate = line.strip()
        if len(candidate) < 4 or len(candidate) > 80:
            return True
        if cls._skip_meta_line(candidate):
            return True
        if cls._looks_like_noise_title(candidate):
            return True
        return False

    @staticmethod
    def _skip_meta_line(line: str) -> bool:
        candidate = line.strip()
        if not candidate:
            return True
        if re.fullmatch(r"[\d\.\-/:年月日万wWkK\s]+", candidate):
            return True
        if re.fullmatch(r"\d{1,2}[-/]\d{1,2}", candidate):
            return True
        if re.fullmatch(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}", candidate):
            return True
        if re.search(r"(分钟前|小时前|天前|昨天|今天)$", candidate):
            return True
        return False

    @staticmethod
    def _looks_like_noise_title(title: str) -> bool:
        candidate = title.strip()
        if not candidate:
            return True
        if any(marker in candidate for marker in NOISE_TITLE_MARKERS):
            return True
        if candidate.count("#") >= 4:
            return True
        if re.fullmatch(r"[\d\.\-/:年月日万wWkK\s]+", candidate):
            return True
        return False

    @staticmethod
    def _is_keyword_placeholder_title(title: str, keyword: str) -> bool:
        normalized_title = re.sub(r"[\s\W_]+", "", title or "", flags=re.UNICODE)
        normalized_keyword = re.sub(r"[\s\W_]+", "", keyword or "", flags=re.UNICODE)
        if not normalized_keyword:
            return False
        if normalized_title == normalized_keyword:
            return True
        return normalized_keyword in normalized_title and len(normalized_title) <= len(normalized_keyword) + 2

    @staticmethod
    def _is_low_quality_topic(title: str, text: str, url: str) -> bool:
        lowered_url = url.lower()
        if any(marker in title for marker in NOISE_TITLE_MARKERS):
            return True
        if any(marker.lower() in lowered_url for marker in ("htmlmap", "baiduspider")):
            return True
        compact = text.replace(" ", "")
        if len(compact) > 500:
            return True
        return False

    def _is_low_quality_item(
        self,
        platform: str,
        source_type: str,
        title: str,
        text: str,
        url: str,
        business_line: str = "",
    ) -> bool:
        lowered_url = url.lower()
        lowered_text = text.lower()
        if any(marker.lower() in lowered_text for marker in NOISE_TEXT_MARKERS):
            return True
        if "baiduspider" in lowered_url or "htmlmap" in lowered_url:
            return True
        if len(title) > 80:
            return True
        if title.count("#") >= 4:
            return True
        if platform == "douyin" and "热门" in title and len(text) > 800:
            return True
        if source_type == "latest_feed" and platform == "douyin" and "/video/" not in lowered_url:
            return True
        if source_type == "latest_feed" and platform == "douyin":
            domain_hit = any(term in f"{title}{text}" for term in self._business_line_terms(business_line))
            if not domain_hit:
                return True
        return False

    @staticmethod
    def _cleanup_profile_processes(profile_dir: Path) -> None:
        profile_arg = f"user-data-dir={profile_dir}"
        try:
            subprocess.run(
                ["pkill", "-f", profile_arg],
                check=False,
                capture_output=True,
                text=True,
            )
            time.sleep(1)
        except FileNotFoundError:
            return


def open_login_browser(platform: str, settings: Settings | None = None) -> Path:
    settings = settings or get_settings()
    profile_dir = settings.resolved_crawl_profile_root / platform
    profile_dir.mkdir(parents=True, exist_ok=True)
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("playwright is not installed in this environment") from exc

    login_url = {
        "xiaohongshu": "https://www.xiaohongshu.com/explore",
        "douyin": "https://www.douyin.com/",
    }.get(platform, "https://www.xiaohongshu.com/explore")

    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            str(profile_dir),
            headless=False,
            viewport={"width": 1440, "height": 960},
        )
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(login_url, wait_until="domcontentloaded", timeout=60000)
        print(f"[{platform}] login page opened. Profile dir: {profile_dir}")
        input("Log in in the browser, then press Enter here to close...")
        context.close()
    return profile_dir
