import re

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models import Base, ContentDraft, ViralItem
from app.schemas import ContentDraftCreate, ContentDraftRead, ViralItemCreate, ViralItemRead
from app.storage.base import StorageBackend


NOISE_MARKERS = (
    "站点地图",
    "Baiduspider",
    "抖音电脑版",
    "htmlmap",
)


class LocalStorageBackend(StorageBackend):
    def __init__(self, database_url: str) -> None:
        connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
        self.engine = create_engine(database_url, future=True, connect_args=connect_args)

    def setup(self) -> None:
        Base.metadata.create_all(self.engine)

    def list_viral_items(self) -> list[ViralItemRead]:
        with Session(self.engine) as session:
            items = session.scalars(select(ViralItem).order_by(ViralItem.id.desc())).all()
            visible_items = [item for item in items if not self._should_hide_viral_item(item)]
            return [self._to_viral_read(item) for item in visible_items]

    def add_viral_item(self, item: ViralItemCreate) -> ViralItemRead:
        with Session(self.engine) as session:
            existing = None
            if item.url:
                existing = session.scalar(
                    select(ViralItem).where(
                        ViralItem.platform == item.platform,
                        ViralItem.url == item.url,
                    )
                )
            if existing is None:
                existing = session.scalar(
                    select(ViralItem).where(
                        ViralItem.platform == item.platform,
                        ViralItem.title == item.title,
                        ViralItem.author == item.author,
                    )
                )
            if existing is not None:
                return self._to_viral_read(existing)
            db_item = ViralItem(**item.model_dump())
            session.add(db_item)
            session.commit()
            session.refresh(db_item)
            return self._to_viral_read(db_item)

    def list_content_drafts(self) -> list[ContentDraftRead]:
        with Session(self.engine) as session:
            items = session.scalars(select(ContentDraft).order_by(ContentDraft.id.desc())).all()
            return [self._to_content_read(item) for item in items]

    def add_content_draft(self, draft: ContentDraftCreate) -> ContentDraftRead:
        with Session(self.engine) as session:
            db_draft = ContentDraft(**draft.model_dump())
            session.add(db_draft)
            session.commit()
            session.refresh(db_draft)
            return self._to_content_read(db_draft)

    @staticmethod
    def _should_hide_viral_item(item: ViralItem) -> bool:
        raw_payload = item.raw_payload or {}
        if not raw_payload.get("crawl_job_id"):
            return False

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

        normalized_title = re.sub(r"[\W_]+", "", title, flags=re.UNICODE)
        normalized_keyword = re.sub(r"[\W_]+", "", keyword, flags=re.UNICODE)
        if normalized_keyword:
            if normalized_title == normalized_keyword:
                return True
            if normalized_keyword in normalized_title and len(normalized_title) <= len(normalized_keyword) + 2:
                return True
        return False

    @staticmethod
    def _to_viral_read(item: ViralItem) -> ViralItemRead:
        return ViralItemRead.model_validate(
            {
                "id": item.id,
                "platform": item.platform,
                "title": item.title,
                "likes": item.likes,
                "comments": item.comments,
                "author": item.author,
                "url": item.url,
                "cover_img": item.cover_img,
                "publish_time": item.publish_time,
                "category": item.category,
                "raw_payload": item.raw_payload or {},
                "created_at": item.created_at,
            }
        )

    @staticmethod
    def _to_content_read(item: ContentDraft) -> ContentDraftRead:
        return ContentDraftRead.model_validate(
            {
                "id": item.id,
                "source_item_id": item.source_item_id,
                "platform": item.platform,
                "category": item.category,
                "title_options": item.title_options or [],
                "hook": item.hook,
                "body": item.body,
                "ending": item.ending,
                "tags": item.tags or [],
                "status": item.status,
                "coach": item.coach,
                "extra": item.extra or {},
                "created_at": item.created_at,
            }
        )
