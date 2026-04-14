from collections import defaultdict

from app.schemas import ContentDraftRead, ViralItemRead


def build_dashboard_payload(
    viral_items: list[ViralItemRead], content_drafts: list[ContentDraftRead]
) -> dict:
    draft_backlog = [draft for draft in content_drafts if draft.status != "已发布"]
    today_shoots = []
    windows = ["09:30", "11:00", "14:30", "16:00", "19:30"]

    for index, draft in enumerate(draft_backlog[:5]):
        analysis = draft.extra.get("analysis", {})
        target = analysis.get("target", "到店新客")
        today_shoots.append(
            {
                "slot": windows[index % len(windows)],
                "title": draft.title_options[0] if draft.title_options else draft.hook,
                "platform": draft.platform,
                "coach": draft.coach or "待分配",
                "focus": target,
                "hook_type": analysis.get("hook_type", "痛点切入"),
            }
        )

    lead_pool = max(len(content_drafts) * 4 + len(viral_items) * 2, 12)
    visits = max(int(lead_pool * 0.38), 4)
    sales = max(int(visits * 0.46), 2)
    revenue = sales * 1680
    close_rate = round((sales / lead_pool) * 100, 1) if lead_pool else 0.0

    roi_by_category: dict[str, dict[str, float]] = defaultdict(
        lambda: {"samples": 0, "likes": 0, "comments": 0}
    )
    for item in viral_items:
        bucket = roi_by_category[item.category]
        bucket["samples"] += 1
        bucket["likes"] += item.likes
        bucket["comments"] += item.comments

    roi_cards = []
    for category, stats in roi_by_category.items():
        estimated_leads = max(int(stats["likes"] / 180), 1)
        estimated_revenue = estimated_leads * 980
        roi_score = round(
            ((stats["likes"] * 0.3) + (stats["comments"] * 2.4)) / max(stats["samples"], 1), 1
        )
        roi_cards.append(
            {
                "category": category,
                "roi_score": roi_score,
                "estimated_leads": estimated_leads,
                "estimated_revenue": estimated_revenue,
                "samples": int(stats["samples"]),
            }
        )
    roi_cards.sort(key=lambda item: item["estimated_revenue"], reverse=True)

    top_sources = sorted(
        viral_items,
        key=lambda item: (item.likes * 0.65 + item.comments * 1.8),
        reverse=True,
    )[:3]

    follow_ups = [
        {
            "name": "评论区主动问动作细节的人",
            "count": max(int(lead_pool * 0.42), 5),
            "action": "先发动作纠正图，再引导预约体态评估。",
        },
        {
            "name": "私信问价格但没留电话的人",
            "count": max(int(lead_pool * 0.26), 3),
            "action": "补一个体验课入口，把选择压力往前台转。",
        },
        {
            "name": "体验后观望超过 48 小时的人",
            "count": max(sales, 2),
            "action": "回顾目标变化，补发对比图和排课建议。",
        },
    ]

    return {
        "today_shoots": today_shoots,
        "weekly_conversion": {
            "leads": lead_pool,
            "visits": visits,
            "sales": sales,
            "revenue": revenue,
            "close_rate": close_rate,
        },
        "roi_cards": roi_cards[:4],
        "top_sources": top_sources,
        "follow_ups": follow_ups,
    }
