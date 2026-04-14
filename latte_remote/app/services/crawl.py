import time
from collections import Counter, defaultdict
from datetime import UTC, datetime

import httpx
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Base, CrawlJob, CrawlWatchAccount, TopicSnapshot, ViralItem
from app.schemas import (
    CrawlCollectedItem,
    CrawlJobCreate,
    CrawlJobRead,
    CrawlWatchAccountCreate,
    CrawlWatchAccountRead,
    TopicSnapshotRead,
    ViralItemCreate,
)
from app.services.business_line_utils import business_line_label, normalize_business_line


NOISE_MARKERS = (
    "站点地图",
    "Baiduspider",
    "抖音电脑版",
    "htmlmap",
)


class CrawlService:
    def __init__(self, settings: Settings) -> None:
        db_url = settings.operational_local_database_url
        connect_args = {"check_same_thread": False} if db_url.startswith("sqlite") else {}
        self.engine = create_engine(db_url, future=True, connect_args=connect_args)
        self.settings = settings
        self._last_remote_sync_at = 0.0
        self._remote_sync_interval_seconds = 45

    def setup(self) -> None:
        Base.metadata.create_all(self.engine)
        self._ensure_tables()
        self._downgrade_placeholder_watch_accounts()

    def seed_if_empty(self) -> None:
        if self.list_watch_accounts():
            return
        seeds = [
            CrawlWatchAccountCreate(
                platform="xiaohongshu",
                business_line="fitness",
                account_name="女性减脂对标号",
                account_handle="fit_target_a",
                account_url="https://www.xiaohongshu.com/user/profile/fitness-demo",
                status="draft",
                notes="观察标题结构和案例型内容。",
            ),
            CrawlWatchAccountCreate(
                platform="douyin",
                business_line="fitness",
                account_name="体态训练对标号",
                account_handle="fit_target_b",
                account_url="https://www.douyin.com/user/MS4wLjABAAAAfitnessdemo",
                status="draft",
                notes="观察首屏钩子和同城转化。",
            ),
            CrawlWatchAccountCreate(
                platform="xiaohongshu",
                business_line="coffee_food",
                account_name="高蛋白咖啡对标号",
                account_handle="coffee_target_a",
                account_url="https://www.xiaohongshu.com/user/profile/coffee-demo",
                status="draft",
                notes="观察餐食和咖啡组合内容。",
            ),
            CrawlWatchAccountCreate(
                platform="douyin",
                business_line="coffee_food",
                account_name="轻食套餐对标号",
                account_handle="coffee_target_b",
                account_url="https://www.douyin.com/user/MS4wLjABAAAAcoffeedemo",
                status="draft",
                notes="观察菜单内容和团购入口。",
            ),
        ]
        for seed in seeds:
            self.add_watch_account(seed)

    def _ensure_tables(self) -> None:
        inspector = inspect(self.engine)
        required = {"crawl_jobs", "topic_snapshots", "crawl_watch_accounts"}
        if not required.issubset(set(inspector.get_table_names())):
            Base.metadata.create_all(self.engine)

    def _downgrade_placeholder_watch_accounts(self) -> None:
        with Session(self.engine) as session:
            accounts = session.scalars(select(CrawlWatchAccount)).all()
            changed = False
            for account in accounts:
                if account.status == "draft":
                    continue
                if not self._is_placeholder_account(account.account_url):
                    continue
                account.status = "draft"
                session.add(account)
                changed = True
            if changed:
                session.commit()

    def list_jobs(self, limit: int = 30) -> list[CrawlJobRead]:
        with Session(self.engine) as session:
            items = session.scalars(
                select(CrawlJob).order_by(CrawlJob.created_at.desc(), CrawlJob.id.desc()).limit(limit)
            ).all()
            return [self._to_job_read(item) for item in items]

    def list_topic_snapshots(self, limit: int = 20) -> list[TopicSnapshotRead]:
        with Session(self.engine) as session:
            items = session.scalars(
                select(TopicSnapshot).order_by(TopicSnapshot.crawl_time.desc(), TopicSnapshot.rank_index.asc()).limit(limit)
            ).all()
            visible = [item for item in items if not self._should_hide_topic_snapshot(item)]
            return [self._to_topic_read(item) for item in visible[:limit]]

    def list_watch_accounts(self, limit: int = 50) -> list[CrawlWatchAccountRead]:
        with Session(self.engine) as session:
            items = session.scalars(
                select(CrawlWatchAccount).order_by(CrawlWatchAccount.created_at.desc(), CrawlWatchAccount.id.desc()).limit(limit)
            ).all()
            return [self._to_watch_account_read(item) for item in items]

    def add_watch_account(self, payload: CrawlWatchAccountCreate) -> CrawlWatchAccountRead:
        with Session(self.engine) as session:
            existing = session.scalar(
                select(CrawlWatchAccount).where(
                    CrawlWatchAccount.platform == payload.platform.strip().lower(),
                    CrawlWatchAccount.account_url == payload.account_url.strip(),
                )
            )
            if existing:
                return self._to_watch_account_read(existing)
            item = CrawlWatchAccount(
                platform=payload.platform.strip().lower(),
                business_line=normalize_business_line(payload.business_line),
                account_name=payload.account_name.strip(),
                account_handle=payload.account_handle.strip(),
                account_url=payload.account_url.strip(),
                status=payload.status.strip() or "active",
                notes=payload.notes.strip(),
                extra=payload.extra,
            )
            session.add(item)
            session.commit()
            session.refresh(item)
            return self._to_watch_account_read(item)

    def create_jobs(
        self,
        platform: str,
        business_line: str,
        keywords: list[str],
        max_items: int = 10,
        source_type: str = "keyword_search",
        extra: dict | None = None,
    ) -> list[CrawlJobRead]:
        jobs: list[CrawlJobRead] = []
        cleaned = [item.strip() for item in keywords if item.strip()]
        keywords_to_use = cleaned or [""]
        for keyword in keywords_to_use:
            payload = CrawlJobCreate(
                platform=platform.strip().lower(),
                business_line=normalize_business_line(business_line),
                source_type=source_type.strip() or "keyword_search",
                keyword=keyword,
                max_items=max_items,
                extra=extra or {},
            )
            jobs.append(self.create_job(payload))
        return jobs

    def create_job(self, payload: CrawlJobCreate) -> CrawlJobRead:
        with Session(self.engine) as session:
            item = CrawlJob(
                platform=payload.platform.strip().lower(),
                business_line=normalize_business_line(payload.business_line),
                source_type=payload.source_type.strip() or "keyword_search",
                keyword=payload.keyword.strip(),
                status="pending",
                max_items=payload.max_items,
                extra=payload.extra,
            )
            session.add(item)
            session.commit()
            session.refresh(item)
            return self._to_job_read(item)

    def create_bootstrap_jobs(self) -> list[CrawlJobRead]:
        created: list[CrawlJobRead] = []

        keyword_bundles = [
            ("xiaohongshu", "fitness", ["女生减脂", "体态改善", "练背显瘦"]),
            ("douyin", "fitness", ["女生减脂", "体态改善", "力量训练"]),
            ("xiaohongshu", "coffee_food", ["高蛋白咖啡", "低卡午餐", "健身后恢复饮品"]),
            ("douyin", "coffee_food", ["高蛋白咖啡", "轻食套餐", "训练后恢复饮品"]),
        ]
        for platform, business_line, keywords in keyword_bundles:
            created.extend(self.create_jobs(platform, business_line, keywords, max_items=8, source_type="keyword_search"))

        latest_bundles = [
            ("xiaohongshu", "fitness"),
            ("douyin", "fitness"),
            ("xiaohongshu", "coffee_food"),
            ("douyin", "coffee_food"),
        ]
        for platform, business_line in latest_bundles:
            created.extend(
                self.create_jobs(
                    platform,
                    business_line,
                    keywords=[""],
                    max_items=8,
                    source_type="latest_feed",
                    extra={"label": "推荐流"},
                )
            )

        topic_bundles = [
            ("xiaohongshu", "fitness", ["减脂", "体态", "力量"]),
            ("douyin", "fitness", ["减脂", "体态", "力量"]),
            ("xiaohongshu", "coffee_food", ["咖啡", "轻食", "恢复饮品"]),
            ("douyin", "coffee_food", ["咖啡", "轻食", "恢复饮品"]),
        ]
        for platform, business_line, keywords in topic_bundles:
            created.extend(self.create_jobs(platform, business_line, keywords, max_items=8, source_type="topic_rank"))

        for account in self.list_watch_accounts():
            if account.status != "active":
                continue
            if self._is_placeholder_account(account.account_url):
                continue
            created.append(
                self.create_job(
                    CrawlJobCreate(
                        platform=account.platform,
                        business_line=account.business_line,
                        source_type="account_watch",
                        keyword=account.account_name,
                        max_items=6,
                        extra={
                            "account_id": account.id,
                            "account_name": account.account_name,
                            "account_url": account.account_url,
                            "account_handle": account.account_handle,
                        },
                    )
                )
            )
        return created

    def create_watch_account_jobs(self, account_ids: list[int] | None = None) -> list[CrawlJobRead]:
        accounts = self.list_watch_accounts()
        selected = [item for item in accounts if not account_ids or item.id in account_ids]
        created = []
        for account in selected:
            if account.status != "active":
                continue
            if self._is_placeholder_account(account.account_url):
                continue
            created.append(
                self.create_job(
                    CrawlJobCreate(
                        platform=account.platform,
                        business_line=account.business_line,
                        source_type="account_watch",
                        keyword=account.account_name,
                        max_items=6,
                        extra={
                            "account_id": account.id,
                            "account_name": account.account_name,
                            "account_url": account.account_url,
                            "account_handle": account.account_handle,
                        },
                    )
                )
            )
        return created

    def claim_next_job(self, worker_name: str, platform_filter: list[str] | None = None) -> CrawlJobRead | None:
        filters = {item.strip().lower() for item in (platform_filter or []) if item.strip()}
        with Session(self.engine) as session:
            jobs = session.scalars(
                select(CrawlJob).where(CrawlJob.status == "pending").order_by(CrawlJob.created_at.asc(), CrawlJob.id.asc())
            ).all()
            selected = None
            for candidate in jobs:
                if filters and candidate.platform not in filters:
                    continue
                selected = candidate
                break
            if selected is None:
                return None
            selected.status = "running"
            selected.runner_name = worker_name
            selected.started_at = datetime.now(UTC)
            selected.error_message = ""
            session.add(selected)
            session.commit()
            session.refresh(selected)
            return self._to_job_read(selected)

    def complete_job(
        self,
        job_id: int,
        worker_name: str,
        items: list[CrawlCollectedItem],
        summary: dict | None = None,
    ) -> CrawlJobRead:
        with Session(self.engine) as session:
            job = session.get(CrawlJob, job_id)
            if job is None:
                raise ValueError(f"crawl job {job_id} not found")

            inserted = 0
            topic_inserted = 0
            for item in items:
                if item.item_type == "topic_snapshot" or job.source_type == "topic_rank":
                    if self._topic_exists(session, job.platform, item.title, item.rank_index, job.keyword):
                        continue
                    topic = TopicSnapshot(
                        platform=job.platform,
                        business_line=job.business_line,
                        keyword=job.keyword,
                        topic_name=item.title[:255],
                        rank_index=item.rank_index,
                        source_page=item.source_page or job.source_type,
                        topic_url=item.url[:500],
                        raw_payload={
                            **item.raw_payload,
                            "crawl_job_id": job.id,
                            "worker_name": worker_name,
                            "account_name": job.extra.get("account_name", ""),
                        },
                    )
                    session.add(topic)
                    topic_inserted += 1
                    continue

                if self._viral_exists(session, job.platform, item):
                    continue
                db_item = ViralItem(
                    platform=job.platform,
                    title=item.title[:255],
                    likes=item.likes,
                    comments=item.comments,
                    author=item.author[:100],
                    url=item.url[:500],
                    cover_img=item.cover_img[:500],
                    publish_time=item.publish_time,
                    category=item.category or "未分类",
                    raw_payload={
                        **item.raw_payload,
                        "source_type": job.source_type,
                        "crawl_job_id": job.id,
                        "keyword": job.keyword,
                        "business_line": job.business_line,
                        "worker_name": worker_name,
                        "fetched_at": datetime.now(UTC).isoformat(),
                        "account_name": job.extra.get("account_name", ""),
                    },
                )
                session.add(db_item)
                inserted += 1

            job.status = "completed"
            job.runner_name = worker_name
            job.items_ingested = inserted + topic_inserted
            job.error_message = ""
            job.finished_at = datetime.now(UTC)
            job.extra = {
                **(job.extra or {}),
                "summary": summary or {},
                "submitted_items": len(items),
                "topic_items": topic_inserted,
                "viral_items": inserted,
            }
            session.add(job)
            session.commit()
            session.refresh(job)
            return self._to_job_read(job)

    def fail_job(self, job_id: int, worker_name: str, error_message: str) -> CrawlJobRead:
        with Session(self.engine) as session:
            job = session.get(CrawlJob, job_id)
            if job is None:
                raise ValueError(f"crawl job {job_id} not found")
            job.status = "failed"
            job.runner_name = worker_name
            job.error_message = error_message[:2000]
            job.finished_at = datetime.now(UTC)
            session.add(job)
            session.commit()
            session.refresh(job)
            return self._to_job_read(job)

    def build_dashboard_payload(self) -> dict:
        jobs = self.list_jobs(limit=36)
        topic_snapshots = self.list_topic_snapshots(limit=12)
        watch_accounts = self.list_watch_accounts(limit=12)

        with Session(self.engine) as session:
            viral_items = session.scalars(select(ViralItem).order_by(ViralItem.id.desc()).limit(160)).all()

        crawled_items = []
        hidden_items = 0
        for item in viral_items:
            raw_payload = item.raw_payload or {}
            if not raw_payload.get("crawl_job_id"):
                continue
            if self._should_hide_crawled_item(item):
                hidden_items += 1
                continue
            crawled_items.append(
                {
                    "id": item.id,
                    "platform": item.platform,
                    "title": item.title,
                    "author": item.author,
                    "likes": item.likes,
                    "comments": item.comments,
                    "url": item.url,
                    "cover_img": item.cover_img,
                    "category": item.category,
                    "keyword": raw_payload.get("keyword", ""),
                    "source_type": raw_payload.get("source_type", "keyword_search"),
                    "account_name": raw_payload.get("account_name", ""),
                    "business_line": business_line_label(raw_payload.get("business_line", "fitness")),
                    "fetched_at": raw_payload.get("fetched_at", ""),
                }
            )
            if len(crawled_items) >= 16:
                break

        status_counter = Counter(job.status for job in jobs)
        platform_counter = Counter(job.platform for job in jobs)
        source_counter = Counter(job.source_type for job in jobs)
        keyword_counter = Counter(item["keyword"] for item in crawled_items if item["keyword"])
        line_counter = Counter(item["business_line"] for item in crawled_items)
        latest_job = jobs[0] if jobs else None

        platform_boards = []
        grouped_jobs: dict[str, list[CrawlJobRead]] = defaultdict(list)
        for job in jobs:
            grouped_jobs[job.platform].append(job)
        for platform, records in grouped_jobs.items():
            latest_status = records[0].status
            platform_boards.append(
                {
                    "platform": platform,
                    "total_jobs": len(records),
                    "pending_jobs": sum(1 for item in records if item.status == "pending"),
                    "running_jobs": sum(1 for item in records if item.status == "running"),
                    "failed_jobs": sum(1 for item in records if item.status == "failed"),
                    "completed_jobs": sum(1 for item in records if item.status == "completed"),
                    "latest_status": latest_status,
                }
            )

        recent_failures = []
        for job in jobs:
            if job.status != "failed":
                continue
            recent_failures.append(
                {
                    "id": job.id,
                    "platform": job.platform,
                    "source_type": job.source_type,
                    "keyword": job.keyword or "--",
                    "error_message": self._summarize_error(job.error_message),
                    "finished_at": job.finished_at,
                }
            )
            if len(recent_failures) >= 6:
                break

        return {
            "crawl_jobs": jobs,
            "crawl_items": crawled_items,
            "topic_snapshots": topic_snapshots,
            "watch_accounts": watch_accounts,
            "crawl_recent_failures": recent_failures,
            "crawl_metrics": {
                "pending_jobs": status_counter.get("pending", 0),
                "running_jobs": status_counter.get("running", 0),
                "completed_jobs": status_counter.get("completed", 0),
                "failed_jobs": status_counter.get("failed", 0),
                "crawled_items": len(crawled_items),
                "hidden_items": hidden_items,
                "topic_snapshots": len(topic_snapshots),
                "latest_job_keyword": latest_job.keyword if latest_job else "--",
            },
            "crawl_platform_boards": platform_boards,
            "crawl_top_keywords": [
                {"keyword": keyword, "count": count} for keyword, count in keyword_counter.most_common(6)
            ],
            "crawl_business_lines": [
                {"name": name, "count": count} for name, count in line_counter.most_common()
            ],
            "crawl_platform_counts": [
                {"platform": platform, "count": count} for platform, count in platform_counter.most_common()
            ],
            "crawl_source_counts": [
                {"source_type": source_type, "count": count} for source_type, count in source_counter.most_common()
            ],
            "crawl_recommended_keywords": {
                "fitness": ["女生减脂", "体态改善", "练背显瘦", "女性力量训练"],
                "coffee_food": ["高蛋白咖啡", "轻食套餐", "低卡午餐", "训练后恢复饮品"],
            },
            "crawl_worker_status": {
                "worker_name": self.settings.crawl_worker_name,
                "server_url": self.settings.crawl_server_base_url,
                "platform_filter": [item.strip() for item in self.settings.crawl_platform_filter.split(",") if item.strip()],
            },
        }

    def sync_remote_state(self, storage=None, force: bool = False) -> bool:
        if not self._should_sync_remote_state():
            return False
        now = time.monotonic()
        if not force and now - self._last_remote_sync_at < self._remote_sync_interval_seconds:
            return False

        try:
            with httpx.Client(timeout=30) as client:
                summary_response = client.get(f"{self.settings.crawl_server_base_url.rstrip('/')}/api/crawl/summary")
                summary_response.raise_for_status()
                summary = summary_response.json()
                viral_response = client.get(f"{self.settings.crawl_server_base_url.rstrip('/')}/api/viral-items")
                viral_response.raise_for_status()
                viral_items = viral_response.json()
        except Exception:
            return False

        with Session(self.engine) as session:
            self._sync_remote_jobs(session, summary.get("crawl_jobs", []))
            self._sync_remote_topics(session, summary.get("topic_snapshots", []))
            self._sync_remote_watch_accounts(session, summary.get("watch_accounts", []))
            session.commit()

        if storage is not None:
            for item in viral_items:
                if self._should_skip_remote_viral_item(item):
                    continue
                raw_payload = item.get("raw_payload") or {}
                try:
                    storage.add_viral_item(
                        ViralItemCreate(
                            platform=item.get("platform", ""),
                            title=item.get("title", ""),
                            likes=item.get("likes", 0),
                            comments=item.get("comments", 0),
                            author=item.get("author", ""),
                            url=item.get("url", ""),
                            cover_img=item.get("cover_img", ""),
                            publish_time=self._parse_datetime(item.get("publish_time")),
                            category=item.get("category", "未分类"),
                            raw_payload=raw_payload,
                        )
                    )
                except Exception:
                    continue

        self._last_remote_sync_at = now
        return True

    def validate_worker_token(self, token: str) -> bool:
        return token == self.settings.crawl_worker_token

    @staticmethod
    def _is_placeholder_account(account_url: str) -> bool:
        lowered = (account_url or "").lower()
        return any(marker in lowered for marker in ("demo", "example.com", "/sample"))

    @staticmethod
    def _should_hide_crawled_item(item: ViralItem) -> bool:
        raw_payload = item.raw_payload or {}
        title = (item.title or "").strip()
        keyword = (raw_payload.get("keyword") or "").strip()
        source_text = (raw_payload.get("source_text") or "").strip()
        url = (item.url or "").strip().lower()

        if not title:
            return True
        if any(marker.lower() in f"{title}\n{source_text}\n{url}".lower() for marker in NOISE_MARKERS):
            return True
        if title.count("#") >= 4 or len(title) > 80:
            return True

        normalized_title = "".join(ch for ch in title if ch.isalnum())
        normalized_keyword = "".join(ch for ch in keyword if ch.isalnum())
        if normalized_keyword:
            if normalized_title == normalized_keyword:
                return True
            if normalized_keyword in normalized_title and len(normalized_title) <= len(normalized_keyword) + 2:
                return True
        return False

    @classmethod
    def _should_skip_remote_viral_item(cls, item: dict) -> bool:
        title = (item.get("title") or "").strip()
        url = (item.get("url") or "").strip().lower()
        raw_payload = item.get("raw_payload") or {}
        source_text = (raw_payload.get("source_text") or "").strip()
        keyword = (raw_payload.get("keyword") or "").strip()

        if not title:
            return True
        if any(marker.lower() in f"{title}\n{source_text}\n{url}".lower() for marker in NOISE_MARKERS):
            return True
        normalized_title = "".join(ch for ch in title if ch.isalnum())
        normalized_keyword = "".join(ch for ch in keyword if ch.isalnum())
        if normalized_keyword and (
            normalized_title == normalized_keyword
            or (normalized_keyword in normalized_title and len(normalized_title) <= len(normalized_keyword) + 2)
        ):
            return True
        return False

    @staticmethod
    def _should_hide_topic_snapshot(item: TopicSnapshot) -> bool:
        title = (item.topic_name or "").strip()
        url = (item.topic_url or "").strip().lower()
        raw_payload = item.raw_payload or {}
        source_text = (raw_payload.get("source_text") or "").strip()
        keyword = (item.keyword or "").strip()
        if not title:
            return True
        if any(marker.lower() in f"{title}\n{source_text}\n{url}".lower() for marker in NOISE_MARKERS):
            return True
        compact_keyword = "".join(ch for ch in keyword if ch.isalnum())
        compact_text = "".join(ch for ch in f"{title}\n{source_text}" if ch.isalnum())
        if compact_keyword and compact_keyword not in compact_text:
            return True
        compact_title = "".join(ch for ch in title if ch.isalnum())
        if compact_keyword and compact_title == compact_keyword:
            return True
        return False

    def _should_sync_remote_state(self) -> bool:
        lowered = self.settings.crawl_server_base_url.lower()
        return not any(marker in lowered for marker in ("127.0.0.1", "localhost", "0.0.0.0"))

    def _sync_remote_jobs(self, session: Session, jobs: list[dict]) -> None:
        for item in jobs:
            created_at = self._parse_datetime(item.get("created_at"))
            existing = session.scalar(
                select(CrawlJob).where(
                    CrawlJob.platform == item.get("platform", ""),
                    CrawlJob.source_type == item.get("source_type", ""),
                    CrawlJob.keyword == item.get("keyword", ""),
                    CrawlJob.created_at == created_at,
                )
            )
            if existing is None:
                existing = CrawlJob(
                    platform=item.get("platform", ""),
                    business_line=item.get("business_line", "fitness"),
                    source_type=item.get("source_type", "keyword_search"),
                    keyword=item.get("keyword", ""),
                    created_at=created_at,
                )
            existing.business_line = item.get("business_line", existing.business_line)
            existing.status = item.get("status", existing.status)
            existing.max_items = item.get("max_items", existing.max_items)
            existing.runner_name = item.get("runner_name", existing.runner_name)
            existing.items_ingested = item.get("items_ingested", existing.items_ingested)
            existing.error_message = item.get("error_message", existing.error_message)
            existing.extra = item.get("extra", existing.extra or {})
            existing.started_at = self._parse_datetime(item.get("started_at"))
            existing.finished_at = self._parse_datetime(item.get("finished_at"))
            existing.updated_at = self._parse_datetime(item.get("updated_at")) or existing.updated_at
            session.add(existing)

    def _sync_remote_topics(self, session: Session, topics: list[dict]) -> None:
        for item in topics:
            crawl_time = self._parse_datetime(item.get("crawl_time"))
            existing = session.scalar(
                select(TopicSnapshot).where(
                    TopicSnapshot.platform == item.get("platform", ""),
                    TopicSnapshot.keyword == item.get("keyword", ""),
                    TopicSnapshot.topic_name == item.get("topic_name", ""),
                    TopicSnapshot.rank_index == item.get("rank_index", 0),
                    TopicSnapshot.crawl_time == crawl_time,
                )
            )
            if existing is None:
                existing = TopicSnapshot(
                    platform=item.get("platform", ""),
                    business_line=item.get("business_line", "fitness"),
                    keyword=item.get("keyword", ""),
                    topic_name=item.get("topic_name", ""),
                    rank_index=item.get("rank_index", 0),
                    crawl_time=crawl_time,
                )
            existing.business_line = item.get("business_line", existing.business_line)
            existing.source_page = item.get("source_page", existing.source_page)
            existing.topic_url = item.get("topic_url", existing.topic_url)
            existing.raw_payload = item.get("raw_payload", existing.raw_payload or {})
            session.add(existing)

    def _sync_remote_watch_accounts(self, session: Session, accounts: list[dict]) -> None:
        for item in accounts:
            account_url = item.get("account_url", "")
            existing = session.scalar(
                select(CrawlWatchAccount).where(
                    CrawlWatchAccount.platform == item.get("platform", ""),
                    CrawlWatchAccount.account_url == account_url,
                )
            )
            if existing is None:
                existing = CrawlWatchAccount(
                    platform=item.get("platform", ""),
                    business_line=item.get("business_line", "fitness"),
                    account_name=item.get("account_name", ""),
                    account_url=account_url,
                )
            existing.business_line = item.get("business_line", existing.business_line)
            existing.account_name = item.get("account_name", existing.account_name)
            existing.account_handle = item.get("account_handle", existing.account_handle)
            existing.status = "draft" if self._is_placeholder_account(account_url) else item.get("status", existing.status)
            existing.notes = item.get("notes", existing.notes)
            existing.extra = item.get("extra", existing.extra or {})
            existing.updated_at = self._parse_datetime(item.get("updated_at")) or existing.updated_at
            session.add(existing)

    @staticmethod
    def _parse_datetime(value):
        if not value:
            return None
        if isinstance(value, datetime):
            return value
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None

    @staticmethod
    def _summarize_error(error_message: str) -> str:
        message = (error_message or "").strip()
        if not message:
            return "--"
        first_line = message.splitlines()[0].strip()
        if len(first_line) <= 180:
            return first_line
        return f"{first_line[:177]}..."

    @staticmethod
    def _viral_exists(session: Session, platform: str, item: CrawlCollectedItem) -> bool:
        if item.url:
            existing = session.scalar(
                select(ViralItem).where(
                    ViralItem.platform == platform,
                    ViralItem.url == item.url,
                )
            )
            return existing is not None
        existing = session.scalar(
            select(ViralItem).where(
                ViralItem.platform == platform,
                ViralItem.title == item.title,
                ViralItem.author == item.author,
            )
        )
        return existing is not None

    @staticmethod
    def _topic_exists(session: Session, platform: str, topic_name: str, rank_index: int, keyword: str) -> bool:
        existing = session.scalar(
            select(TopicSnapshot).where(
                TopicSnapshot.platform == platform,
                TopicSnapshot.topic_name == topic_name,
                TopicSnapshot.rank_index == rank_index,
                TopicSnapshot.keyword == keyword,
            )
        )
        return existing is not None

    @staticmethod
    def _to_job_read(item: CrawlJob) -> CrawlJobRead:
        return CrawlJobRead.model_validate(
            {
                "id": item.id,
                "platform": item.platform,
                "business_line": item.business_line,
                "source_type": item.source_type,
                "keyword": item.keyword,
                "status": item.status,
                "max_items": item.max_items,
                "runner_name": item.runner_name,
                "items_ingested": item.items_ingested,
                "error_message": item.error_message,
                "extra": item.extra or {},
                "created_at": item.created_at,
                "started_at": item.started_at,
                "finished_at": item.finished_at,
                "updated_at": item.updated_at,
            }
        )

    @staticmethod
    def _to_topic_read(item: TopicSnapshot) -> TopicSnapshotRead:
        return TopicSnapshotRead.model_validate(
            {
                "id": item.id,
                "platform": item.platform,
                "business_line": item.business_line,
                "keyword": item.keyword,
                "topic_name": item.topic_name,
                "rank_index": item.rank_index,
                "source_page": item.source_page,
                "topic_url": item.topic_url,
                "raw_payload": item.raw_payload or {},
                "crawl_time": item.crawl_time,
            }
        )

    @staticmethod
    def _to_watch_account_read(item: CrawlWatchAccount) -> CrawlWatchAccountRead:
        return CrawlWatchAccountRead.model_validate(
            {
                "id": item.id,
                "platform": item.platform,
                "business_line": item.business_line,
                "account_name": item.account_name,
                "account_handle": item.account_handle,
                "account_url": item.account_url,
                "status": item.status,
                "notes": item.notes,
                "extra": item.extra or {},
                "created_at": item.created_at,
                "updated_at": item.updated_at,
            }
        )
