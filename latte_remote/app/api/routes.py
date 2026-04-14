from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.config import get_settings
from app.schemas import (
    ContentDraftCreate,
    CrawlJobCreate,
    CrawlWatchAccountCreate,
    CrawlWorkerCompleteRequest,
    CrawlWorkerFailRequest,
    CrawlWorkerPollRequest,
    CustomerLeadCreate,
    ConversionRecordCreate,
    DailyMeituanRecordCreate,
    DailyOperationRecordCreate,
    OverviewResponse,
    ViralItemCreate,
)
from app.services.business_line_utils import (
    business_line_label,
    infer_business_line,
    normalize_business_line,
)
from app.services.dashboard import build_dashboard_payload
from app.services.platform_blueprint import build_platform_blueprint
from app.services.pipeline import run_sample_pipeline


router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


def _module_pages() -> list[dict[str, str]]:
    return [
        {"key": "home", "label": "总控台", "path": "/"},
        {"key": "growth", "label": "增长蓝图", "path": "/growth-machine"},
        {"key": "content", "label": "内容中心", "path": "/content-center"},
        {"key": "crawl", "label": "采集中心", "path": "/crawl-center"},
        {"key": "operations", "label": "运营中心", "path": "/operations-center"},
        {"key": "revenue", "label": "营收中心", "path": "/revenue-center"},
        {"key": "meituan", "label": "美团台账", "path": "/meituan-center"},
    ]


def _build_page_context(request: Request, active_page: str) -> dict[str, Any]:
    storage = request.app.state.storage
    revenue_service = request.app.state.revenue_service
    operations_service = request.app.state.operations_service
    meituan_service = request.app.state.meituan_service
    crawl_service = request.app.state.crawl_service
    settings = get_settings()
    _refresh_remote_crawl_state(request)

    viral_items = storage.list_viral_items()
    content_drafts = storage.list_content_drafts()
    dashboard_data = build_dashboard_payload(viral_items, content_drafts)
    revenue_data = revenue_service.build_dashboard_payload()
    operations_data = operations_service.build_dashboard_payload()
    meituan_data = meituan_service.build_dashboard_payload()
    crawl_data = crawl_service.build_dashboard_payload()
    blueprint_data = build_platform_blueprint()

    draft_id = request.query_params.get("draft_id", "").strip()
    selected_draft = next((item for item in content_drafts if str(item.id) == draft_id), None) if draft_id else None
    prefill_topic = request.query_params.get("topic", "").strip()
    prefill_platform = request.query_params.get("platform", "").strip()
    prefill_business_line = request.query_params.get("business_line", "").strip()
    prefill_task_name = request.query_params.get("task_name", "").strip()
    selected_business_line = (
        normalize_business_line(prefill_business_line)
        if prefill_business_line
        else (
            selected_draft.extra.get("business_line")
        if selected_draft and selected_draft.extra.get("business_line")
        else infer_business_line(
            topic=(selected_draft.title_options[0] if selected_draft and selected_draft.title_options else (selected_draft.hook if selected_draft else prefill_topic)),
            category=selected_draft.category if selected_draft else "",
            tags=selected_draft.tags if selected_draft else [],
            platform=selected_draft.platform if selected_draft else prefill_platform,
        )
        )
    )
    operation_prefill = {
        "draft_id": draft_id,
        "topic": selected_draft.title_options[0] if selected_draft and selected_draft.title_options else (selected_draft.hook if selected_draft else prefill_topic),
        "platform": selected_draft.platform if selected_draft else (prefill_platform or "xiaohongshu"),
        "business_line": selected_business_line,
        "task_name": prefill_task_name or "发布短视频",
    }
    operation_quick_picks = [
        {
            "id": item.id,
            "label": item.title_options[0] if item.title_options else item.hook,
            "platform": item.platform,
            "business_line": business_line_label(
                item.extra.get("business_line")
                if item.extra.get("business_line")
                else infer_business_line(
                    topic=item.title_options[0] if item.title_options else item.hook,
                    category=item.category,
                    tags=item.tags,
                    platform=item.platform,
                )
            ),
            "category": item.category,
            "status": item.status,
            "coach": item.coach,
        }
        for item in content_drafts[:8]
    ]

    return {
        "app_name": settings.app_name,
        "storage_backend": settings.effective_storage_backend,
        "local_mirror_enabled": settings.local_mirror_enabled,
        "local_source_of_truth": settings.local_source_of_truth,
        "notion_sync_enabled": settings.notion_sync_requested and settings.notion_sync_configured,
        "notion_operations_sync_enabled": settings.notion_operations_sync_configured,
        "notice": request.query_params.get("notice", ""),
        "active_page": active_page,
        "module_pages": _module_pages(),
        "operation_prefill": operation_prefill,
        "operation_quick_picks": operation_quick_picks,
        "viral_items": viral_items[:8],
        "content_drafts": content_drafts[:8],
        **dashboard_data,
        **revenue_data,
        **operations_data,
        **meituan_data,
        **crawl_data,
        **blueprint_data,
    }


@router.get("/health")
def healthcheck() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/api/overview", response_model=OverviewResponse)
def get_overview(request: Request) -> OverviewResponse:
    storage = request.app.state.storage
    settings = get_settings()
    return OverviewResponse(
        storage_backend=settings.effective_storage_backend,
        viral_items=len(storage.list_viral_items()),
        content_drafts=len(storage.list_content_drafts()),
    )


def _refresh_remote_crawl_state(request: Request) -> None:
    try:
        request.app.state.crawl_service.sync_remote_state(request.app.state.storage)
    except Exception:
        return


@router.post("/api/viral-items")
def create_viral_item(payload: ViralItemCreate, request: Request):
    return request.app.state.storage.add_viral_item(payload)


@router.get("/api/viral-items")
def list_viral_items(request: Request):
    _refresh_remote_crawl_state(request)
    return request.app.state.storage.list_viral_items()


@router.post("/api/content-drafts")
def create_content_draft(payload: ContentDraftCreate, request: Request):
    return request.app.state.storage.add_content_draft(payload)


@router.get("/api/content-drafts")
def list_content_drafts(request: Request):
    return request.app.state.storage.list_content_drafts()


@router.get("/api/crawl/jobs")
def list_crawl_jobs(request: Request):
    _refresh_remote_crawl_state(request)
    return request.app.state.crawl_service.list_jobs()


@router.get("/api/crawl/summary")
def crawl_summary(request: Request):
    _refresh_remote_crawl_state(request)
    return request.app.state.crawl_service.build_dashboard_payload()


@router.get("/api/crawl/topic-snapshots")
def list_topic_snapshots(request: Request):
    _refresh_remote_crawl_state(request)
    return request.app.state.crawl_service.list_topic_snapshots()


@router.get("/api/crawl/watch-accounts")
def list_watch_accounts(request: Request):
    _refresh_remote_crawl_state(request)
    return request.app.state.crawl_service.list_watch_accounts()


@router.post("/api/crawl/jobs")
def create_crawl_job(
    request: Request,
    platform: str = Form(...),
    business_line: str = Form(default="fitness"),
    source_type: str = Form(default="keyword_search"),
    keywords: str = Form(...),
    max_items: int = Form(default=10),
):
    jobs = request.app.state.crawl_service.create_jobs(
        platform=platform,
        business_line=business_line,
        keywords=[item.strip() for item in keywords.splitlines()],
        max_items=max_items,
        source_type=source_type,
    )
    return RedirectResponse(url=f"/crawl-center?notice=crawl_jobs_created&count={len(jobs)}", status_code=303)


@router.post("/api/crawl/jobs/bootstrap")
def bootstrap_crawl_jobs(request: Request):
    jobs = request.app.state.crawl_service.create_bootstrap_jobs()
    return RedirectResponse(url=f"/crawl-center?notice=crawl_jobs_bootstrapped&count={len(jobs)}", status_code=303)


@router.post("/api/crawl/jobs/json")
def create_crawl_job_json(payload: CrawlJobCreate, request: Request):
    return request.app.state.crawl_service.create_job(payload)


@router.post("/api/crawl/watch-accounts")
def create_watch_account(payload: CrawlWatchAccountCreate, request: Request):
    return request.app.state.crawl_service.add_watch_account(payload)


@router.post("/api/crawl/watch-accounts/form")
def create_watch_account_form(
    request: Request,
    platform: str = Form(...),
    business_line: str = Form(default="fitness"),
    account_name: str = Form(...),
    account_handle: str = Form(default=""),
    account_url: str = Form(...),
    notes: str = Form(default=""),
):
    request.app.state.crawl_service.add_watch_account(
        CrawlWatchAccountCreate(
            platform=platform,
            business_line=business_line,
            account_name=account_name.strip(),
            account_handle=account_handle.strip(),
            account_url=account_url.strip(),
            notes=notes.strip(),
        )
    )
    return RedirectResponse(url="/crawl-center?notice=watch_account_saved", status_code=303)


@router.post("/api/crawl/watch-accounts/jobs")
def bootstrap_watch_account_jobs(request: Request):
    jobs = request.app.state.crawl_service.create_watch_account_jobs()
    return RedirectResponse(url=f"/crawl-center?notice=watch_jobs_created&count={len(jobs)}", status_code=303)


@router.post("/api/crawl/worker/next")
def claim_next_crawl_job(payload: CrawlWorkerPollRequest, request: Request):
    crawl_service = request.app.state.crawl_service
    if not crawl_service.validate_worker_token(payload.worker_token):
        raise HTTPException(status_code=403, detail="invalid worker token")
    job = crawl_service.claim_next_job(payload.worker_name, payload.platform_filter)
    return {"job": job}


@router.post("/api/crawl/worker/jobs/{job_id}/complete")
def complete_crawl_job(job_id: int, payload: CrawlWorkerCompleteRequest, request: Request):
    crawl_service = request.app.state.crawl_service
    if not crawl_service.validate_worker_token(payload.worker_token):
        raise HTTPException(status_code=403, detail="invalid worker token")
    job = crawl_service.complete_job(job_id, payload.worker_name, payload.items, payload.summary)
    return {"job": job}


@router.post("/api/crawl/worker/jobs/{job_id}/fail")
def fail_crawl_job(job_id: int, payload: CrawlWorkerFailRequest, request: Request):
    crawl_service = request.app.state.crawl_service
    if not crawl_service.validate_worker_token(payload.worker_token):
        raise HTTPException(status_code=403, detail="invalid worker token")
    job = crawl_service.fail_job(job_id, payload.worker_name, payload.error_message)
    return {"job": job}


@router.get("/api/leads")
def list_leads(request: Request):
    return request.app.state.lead_conversion_service.list_leads()


@router.post("/api/leads")
def create_lead(payload: CustomerLeadCreate, request: Request):
    return request.app.state.lead_conversion_service.create_lead(payload)


@router.get("/api/conversions")
def list_conversions(request: Request):
    return request.app.state.lead_conversion_service.list_conversions()


@router.post("/api/conversions")
def create_conversion(payload: ConversionRecordCreate, request: Request):
    return request.app.state.lead_conversion_service.create_conversion(payload)


@router.get("/api/growth-data/summary")
def lead_conversion_summary(request: Request):
    return request.app.state.lead_conversion_service.build_dashboard_payload()


@router.post("/api/pipeline/bootstrap")
def bootstrap_pipeline(request: Request):
    return run_sample_pipeline(request.app.state.storage)


@router.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    return templates.TemplateResponse(request=request, name="dashboard.html", context=_build_page_context(request, "home"))


@router.get("/growth-machine", response_class=HTMLResponse)
def growth_machine_page(request: Request):
    return templates.TemplateResponse(request=request, name="growth_machine.html", context=_build_page_context(request, "growth"))


@router.get("/content-center", response_class=HTMLResponse)
def content_center_page(request: Request):
    return templates.TemplateResponse(request=request, name="content_center.html", context=_build_page_context(request, "content"))


@router.get("/crawl-center", response_class=HTMLResponse)
def crawl_center_page(request: Request):
    return templates.TemplateResponse(request=request, name="crawl_center.html", context=_build_page_context(request, "crawl"))


@router.get("/operations-center", response_class=HTMLResponse)
def operations_center_page(request: Request):
    return templates.TemplateResponse(request=request, name="operations_center.html", context=_build_page_context(request, "operations"))


@router.get("/revenue-center", response_class=HTMLResponse)
def revenue_center_page(request: Request):
    return templates.TemplateResponse(request=request, name="revenue_center.html", context=_build_page_context(request, "revenue"))


@router.get("/meituan-center", response_class=HTMLResponse)
def meituan_center_page(request: Request):
    return templates.TemplateResponse(request=request, name="meituan_center.html", context=_build_page_context(request, "meituan"))


@router.get("/api/command-center/blueprint")
def command_center_blueprint():
    return build_platform_blueprint()


@router.get("/api/blueprint/platforms")
def blueprint_platforms():
    return build_platform_blueprint()["platform_boards"]


@router.get("/api/blueprint/business-lines")
def blueprint_business_lines():
    return build_platform_blueprint()["business_lines"]


@router.get("/api/blueprint/interface-layers")
def blueprint_interface_layers():
    payload = build_platform_blueprint()
    return {
        "interface_layers": payload["interface_layers"],
        "platform_api_targets": payload["platform_api_targets"],
    }


@router.get("/api/blueprint/growth-machine")
def blueprint_growth_machine():
    payload = build_platform_blueprint()
    return {
        "growth_flywheel": payload["growth_flywheel"],
        "system_map": payload["system_map"],
        "content_mix": payload["content_mix"],
        "daily_sop": payload["daily_sop"],
        "kpi_matrix": payload["kpi_matrix"],
        "data_hubs": payload["data_hubs"],
        "people_roles": payload["people_roles"],
        "execution_timeline": payload["execution_timeline"],
    }


@router.get("/api/revenue/records")
def list_revenue_records(request: Request):
    return request.app.state.revenue_service.list_records()


@router.get("/api/revenue/summary")
def revenue_summary(request: Request):
    return request.app.state.revenue_service.build_dashboard_payload()


@router.post("/revenue/upload")
async def upload_revenue(
    request: Request,
    image: UploadFile | None = File(default=None),
    business_date: str = Form(default=""),
    coffee_revenue: float | None = Form(default=None),
    meal_revenue: float | None = Form(default=None),
    total_revenue: float | None = Form(default=None),
    source_label: str = Form(default="咖啡餐食日结"),
    notes: str = Form(default=""),
):
    revenue_service = request.app.state.revenue_service
    recognized = {}
    upload_filename = ""
    source_type = "manual"
    has_manual_values = any(
        value is not None and value != "" for value in [business_date, coffee_revenue, meal_revenue, total_revenue]
    ) or bool(notes.strip())

    if not (image and image.filename) and not has_manual_values:
        return RedirectResponse(url="/revenue-center?notice=revenue_empty", status_code=303)

    if image and image.filename:
        image_bytes = await image.read()
        upload_filename = revenue_service.save_upload(image_bytes, image.filename)
        try:
            recognized = revenue_service.recognize_revenue_image(image_bytes)
        except Exception:
            if not has_manual_values:
                return RedirectResponse(url="/revenue-center?notice=revenue_model_failed", status_code=303)
        source_type = "vision"

    payload = revenue_service.compose_revenue_record(
        recognized=recognized,
        business_date_text=business_date.strip(),
        coffee_revenue=coffee_revenue,
        meal_revenue=meal_revenue,
        total_revenue=total_revenue,
        notes=notes,
        upload_filename=upload_filename,
        source_type=source_type,
        source_label=source_label.strip() or "咖啡餐食日结",
    )
    revenue_service.upsert_record(payload)
    return RedirectResponse(url="/revenue-center?notice=revenue_saved", status_code=303)


@router.get("/api/operations/records")
def list_operation_records(request: Request):
    return request.app.state.operations_service.list_records()


@router.get("/api/operations/summary")
def operations_summary(request: Request):
    return request.app.state.operations_service.build_dashboard_payload()


@router.get("/api/operations/diagnostics")
def operations_diagnostics(
    request: Request,
    business_line: str = "",
    platform: str = "",
    topic: str = "",
):
    records = request.app.state.operations_service.list_records()
    filtered = records
    if business_line.strip():
        target_line = normalize_business_line(business_line)
        filtered = [item for item in filtered if normalize_business_line(item.business_line) == target_line]
    if platform.strip():
        filtered = [item for item in filtered if item.platform == platform.strip()]
    if topic.strip():
        filtered = [item for item in filtered if topic.strip().lower() in item.topic.lower()]
    return request.app.state.operations_service.build_diagnostics_payload(filtered)


@router.post("/operations/update")
async def update_operations(
    request: Request,
    operation_date: str = Form(...),
    business_line: str = Form(default="fitness"),
    platform: str = Form(...),
    topic: str = Form(...),
    task_name: str = Form(...),
    completed: str = Form(default="false"),
    plays: int = Form(default=0),
    likes: int = Form(default=0),
    comments: int = Form(default=0),
    shares: int = Form(default=0),
    saves: int = Form(default=0),
    leads: int = Form(default=0),
    visits: int = Form(default=0),
    sales: int = Form(default=0),
    notes: str = Form(default=""),
):
    operations_service = request.app.state.operations_service
    payload = DailyOperationRecordCreate(
        operation_date=operation_date,
        business_line=business_line.strip() or "fitness",
        platform=platform.strip() or "xiaohongshu",
        topic=topic.strip(),
        task_name=task_name.strip() or "发布短视频",
        completed=completed == "true",
        plays=plays,
        likes=likes,
        comments=comments,
        shares=shares,
        saves=saves,
        leads=leads,
        visits=visits,
        sales=sales,
        notes=notes.strip(),
    )
    record = operations_service.upsert_record(payload)
    notion_sync_service = request.app.state.notion_sync_service
    try:
        notion_sync_service.sync_operation(record)
    except Exception:
        pass
    return RedirectResponse(url="/operations-center?notice=operations_saved", status_code=303)


@router.get("/api/meituan/records")
def list_meituan_records(request: Request):
    return request.app.state.meituan_service.list_records()


@router.get("/api/meituan/summary")
def meituan_summary(request: Request):
    return request.app.state.meituan_service.build_dashboard_payload()


@router.post("/meituan/update")
async def update_meituan(
    request: Request,
    business_date: str = Form(...),
    business_line: str = Form(default="fitness"),
    store_name: str = Form(default="LATTE"),
    exposure: int = Form(default=0),
    shop_visits: int = Form(default=0),
    orders: int = Form(default=0),
    paid_orders: int = Form(default=0),
    revenue: float = Form(default=0),
    avg_order_value: float = Form(default=0),
    rating: float = Form(default=0),
    review_count: int = Form(default=0),
    bad_review_count: int = Form(default=0),
    refund_count: int = Form(default=0),
    notes: str = Form(default=""),
):
    payload = DailyMeituanRecordCreate(
        business_date=business_date,
        business_line=business_line.strip() or "fitness",
        store_name=store_name.strip() or "LATTE",
        exposure=exposure,
        shop_visits=shop_visits,
        orders=orders,
        paid_orders=paid_orders,
        revenue=revenue,
        avg_order_value=avg_order_value,
        rating=rating,
        review_count=review_count,
        bad_review_count=bad_review_count,
        refund_count=refund_count,
        notes=notes.strip(),
    )
    request.app.state.meituan_service.upsert_record(payload)
    return RedirectResponse(url="/meituan-center?notice=meituan_saved", status_code=303)
