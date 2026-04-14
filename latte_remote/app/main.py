from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes import router
from app.config import get_settings
from app.services.crawl import CrawlService
from app.services.leads import LeadConversionService
from app.services.meituan import MeituanService
from app.services.notion_sync import NotionOperationsSyncService
from app.services.operations import OperationsService
from app.services.pipeline import run_sample_pipeline
from app.services.revenue import RevenueService
from app.storage.factory import build_storage


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    storage = build_storage(settings)
    revenue_service = RevenueService(settings)
    operations_service = OperationsService(settings)
    meituan_service = MeituanService(settings)
    crawl_service = CrawlService(settings)
    lead_conversion_service = LeadConversionService(settings)
    notion_sync_service = NotionOperationsSyncService(settings)
    storage.setup()
    revenue_service.setup()
    operations_service.setup()
    meituan_service.setup()
    crawl_service.setup()
    lead_conversion_service.setup()
    notion_sync_service.setup()
    if settings.local_source_of_truth:
        if not storage.list_viral_items() and not storage.list_content_drafts():
            run_sample_pipeline(storage)
    revenue_service.seed_if_empty()
    operations_service.seed_if_empty()
    meituan_service.seed_if_empty()
    crawl_service.seed_if_empty()
    lead_conversion_service.seed_if_empty()
    if hasattr(storage, "backfill_mirror"):
        storage.backfill_mirror()
    try:
        crawl_service.sync_remote_state(storage, force=True)
    except Exception:
        pass
    app.state.storage = storage
    app.state.revenue_service = revenue_service
    app.state.operations_service = operations_service
    app.state.meituan_service = meituan_service
    app.state.crawl_service = crawl_service
    app.state.lead_conversion_service = lead_conversion_service
    app.state.notion_sync_service = notion_sync_service
    yield


settings = get_settings()
app = FastAPI(title=settings.app_name, lifespan=lifespan)
app.include_router(router)
