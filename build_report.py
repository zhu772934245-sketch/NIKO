from pathlib import Path
import json
from datetime import date, datetime

PROJECT_ROOT = Path(__file__).resolve().parent
CLOUD_DATA_DIR = PROJECT_ROOT / "cloud" / "data"
REPORTS_DIR = PROJECT_ROOT / "cloud" / "reports"

BRAND = "#b98367"
OK = "#4f8c67"
WARN = "#c47c30"
DANGER = "#c45151"

CSS = """
* { box-sizing: border-box; margin: 0; padding: 0; }
body { font-family: system-ui, sans-serif; background: #fff; color: #222; }
.page { max-width: 900px; margin: 0 auto; padding: 32px; }
.header { border-bottom: 3px solid {brand}; padding-bottom: 16px; margin-bottom: 24px; }
.header h1 { font-size: 22px; color: {brand}; font-weight: 700; }
.header .meta { font-size: 13px; color: #888; margin-top: 4px; }
.card { border: 1px solid #e5e5e5; border-radius: 8px; padding: 20px; margin-bottom: 20px; }
.card-title { font-size: 14px; font-weight: 600; color: #555; margin-bottom: 14px; border-left: 3px solid {brand}; padding-left: 8px; }
.kpi-row { display: flex; gap: 12px; flex-wrap: wrap; }
.kpi-box { flex: 1; min-width: 140px; border: 1px solid #e5e5e5; border-radius: 8px; padding: 16px; text-align: center; }
.kpi-label { font-size: 12px; color: #888; margin-bottom: 6px; }
.kpi-value { font-size: 20px; font-weight: 700; color: {brand}; }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th { background: #f7f3f0; color: #555; font-weight: 600; padding: 8px 10px; text-align: left; border-bottom: 2px solid #e5e5e5; }
td { padding: 8px 10px; border-bottom: 1px solid #f0f0f0; }
tr:last-child td { border-bottom: none; }
.funnel-row { display: flex; align-items: center; gap: 0; }
.funnel-box { flex: 1; border: 1px solid #e5e5e5; border-radius: 8px; padding: 16px; text-align: center; }
.funnel-label { font-size: 12px; color: #888; margin-bottom: 4px; }
.funnel-value { font-size: 22px; font-weight: 700; color: {brand}; }
.funnel-arrow { font-size: 20px; color: #ccc; padding: 0 6px; }
.progress-wrap { margin-top: 8px; }
.progress-label { display: flex; justify-content: space-between; font-size: 12px; color: #888; margin-bottom: 3px; }
.progress-bar { height: 8px; background: #f0f0f0; border-radius: 4px; overflow: hidden; }
.progress-fill { height: 100%; border-radius: 4px; background: {brand}; }
.store-cards { display: flex; gap: 16px; flex-wrap: wrap; }
.store-card { flex: 1; min-width: 200px; border: 1px solid #e5e5e5; border-radius: 8px; padding: 16px; }
.store-name { font-size: 13px; font-weight: 600; margin-bottom: 12px; color: #333; }
.rank-1 { color: #c47c30; font-weight: 700; }
.rank-2 { color: #888; font-weight: 700; }
.rank-3 { color: #a07050; font-weight: 700; }
@media print {
  .card { border: 1px solid #ccc; box-shadow: none; }
  .kpi-box { border: 1px solid #ccc; }
  .funnel-box { border: 1px solid #ccc; }
  .store-card { border: 1px solid #ccc; }
}
""".replace("{brand}", BRAND)


def load_json(name):
    return json.loads((CLOUD_DATA_DIR / name).read_text(encoding="utf-8"))


def fmt_currency(v):
    return f"RMB {v:,.0f}"


def fmt_rate(v):
    if isinstance(v, str):
        return v
    return f"{v:.0f}%"


def rank_class(i):
    return ["rank-1", "rank-2", "rank-3"][i] if i < 3 else ""


def html_page(title, body):
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>{CSS}</style>
</head>
<body>
<div class="page">
{body}
</div>
</body>
</html>"""


def build_weekly_report(week_key=None):
    agg = load_json("staff-aggregates.json")
    weekly = agg["weekly"]

    if week_key is None:
        week_key = sorted(weekly.keys(), reverse=True)[0]

    w = weekly[week_key]
    current_month = week_key[:7]  # "2026-W15" -> "2026" but we need month
    # derive month from aggregates current_month
    month_key = agg.get("current_month", agg["available_months"][-1])
    m = agg["monthly"][month_key]

    date_range = w["date_range"]
    generated = datetime.now().strftime("%Y-%m-%d %H:%M")

    # Section 1: Header
    header = f"""
<div class="header">
  <h1>LATTE 本周经营周报</h1>
  <div class="meta">{date_range} &nbsp;|&nbsp; 生成时间：{generated}</div>
</div>"""

    # Section 2: KPI row
    kpi = f"""
<div class="card">
  <div class="card-title">本周核心指标</div>
  <div class="kpi-row">
    <div class="kpi-box"><div class="kpi-label">本周业绩</div><div class="kpi-value">{fmt_currency(w['total_revenue'])}</div></div>
    <div class="kpi-box"><div class="kpi-label">本周课时</div><div class="kpi-value">{w['total_hours']}</div></div>
    <div class="kpi-box"><div class="kpi-label">本周新增资源</div><div class="kpi-value">{w['total_resources']}</div></div>
    <div class="kpi-box"><div class="kpi-label">本周成交</div><div class="kpi-value">{w['total_deals']}</div></div>
  </div>
</div>"""

    # Section 3: 双店对比
    store_rows = "".join(
        f"<tr><td>{s['store']}</td><td>{fmt_currency(s['revenue'])}</td><td>{s['hours']}</td><td>{s['resources']}</td></tr>"
        for s in w["stores"]
    )
    dual_store = f"""
<div class="card">
  <div class="card-title">双店对比</div>
  <table>
    <thead><tr><th>门店</th><th>本周业绩</th><th>本周课时</th><th>本周资源</th></tr></thead>
    <tbody>{store_rows}</tbody>
  </table>
</div>"""

    # Section 4: 转化漏斗 (资源→课时→成交)
    funnel = f"""
<div class="card">
  <div class="card-title">本周转化漏斗</div>
  <div class="funnel-row">
    <div class="funnel-box"><div class="funnel-label">资源</div><div class="funnel-value">{w['total_resources']}</div></div>
    <div class="funnel-arrow">→</div>
    <div class="funnel-box"><div class="funnel-label">课时</div><div class="funnel-value">{w['total_hours']}</div></div>
    <div class="funnel-arrow">→</div>
    <div class="funnel-box"><div class="funnel-label">成交</div><div class="funnel-value">{w['total_deals']}</div></div>
  </div>
</div>"""

    # Section 5: 教练排行 top 5 (from monthly coach_stats)
    coaches = sorted(m["coach_stats"], key=lambda x: x["score"], reverse=True)[:5]
    coach_rows = "".join(
        f'<tr><td class="{rank_class(i)}">{i+1}</td><td>{c["coach"]}</td><td>{c["store"]}</td>'
        f'<td>{fmt_currency(c["revenue"])}</td><td>{c["hours"]}</td><td>{c["trial_rate"]}</td></tr>'
        for i, c in enumerate(coaches)
    )
    coach_table = f"""
<div class="card">
  <div class="card-title">教练排行（月度数据 Top 5）</div>
  <table>
    <thead><tr><th>排名</th><th>教练</th><th>门店</th><th>业绩</th><th>课时</th><th>体验转化率</th></tr></thead>
    <tbody>{coach_rows}</tbody>
  </table>
</div>"""

    body = header + kpi + dual_store + funnel + coach_table
    html = html_page(f"LATTE 周报 {week_key}", body)

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    out = REPORTS_DIR / f"weekly_{week_key}.html"
    out.write_text(html, encoding="utf-8")
    print(f"Weekly report: {out}")
    return out


def build_monthly_report(month_key=None):
    agg = load_json("staff-aggregates.json")

    if month_key is None:
        month_key = agg.get("current_month", agg["available_months"][-1])

    m = agg["monthly"][month_key]
    generated = datetime.now().strftime("%Y-%m-%d %H:%M")

    # Section 1: Header
    header = f"""
<div class="header">
  <h1>LATTE 月度经营月报</h1>
  <div class="meta">{month_key} &nbsp;|&nbsp; 生成时间：{generated}</div>
</div>"""

    # Section 2: KPI row (5 boxes)
    kpi = f"""
<div class="card">
  <div class="card-title">月度核心指标</div>
  <div class="kpi-row">
    <div class="kpi-box"><div class="kpi-label">月度业绩</div><div class="kpi-value">{fmt_currency(m['total_revenue'])}</div></div>
    <div class="kpi-box"><div class="kpi-label">月度课时</div><div class="kpi-value">{m['total_hours']}</div></div>
    <div class="kpi-box"><div class="kpi-label">新增资源</div><div class="kpi-value">{m['total_resources']}</div></div>
    <div class="kpi-box"><div class="kpi-label">成交人数</div><div class="kpi-value">{m['total_deals']}</div></div>
    <div class="kpi-box"><div class="kpi-label">综合完成率</div><div class="kpi-value">{fmt_rate(m['combined_rate'])}</div></div>
  </div>
</div>"""

    # Section 3: 双店进度 cards
    def store_card(s):
        rev_pct = min(int(s["revenue_rate"].rstrip("%")), 100)
        hrs_pct = min(int(s["hours_rate"].rstrip("%")), 100)
        return f"""
    <div class="store-card">
      <div class="store-name">{s['store']}</div>
      <div class="progress-wrap">
        <div class="progress-label"><span>业绩 {fmt_currency(s['revenue'])}</span><span>{s['revenue_rate']}</span></div>
        <div class="progress-bar"><div class="progress-fill" style="width:{rev_pct}%"></div></div>
      </div>
      <div class="progress-wrap" style="margin-top:10px">
        <div class="progress-label"><span>课时 {s['hours']}</span><span>{s['hours_rate']}</span></div>
        <div class="progress-bar"><div class="progress-fill" style="width:{hrs_pct}%"></div></div>
      </div>
    </div>"""

    store_cards_html = "".join(store_card(s) for s in m["stores"])
    dual_progress = f"""
<div class="card">
  <div class="card-title">双店进度</div>
  <div class="store-cards">{store_cards_html}
  </div>
</div>"""

    # Section 4: 转化漏斗 (资源→到店→体验→成交)
    funnel = f"""
<div class="card">
  <div class="card-title">转化漏斗</div>
  <div class="funnel-row">
    <div class="funnel-box"><div class="funnel-label">资源</div><div class="funnel-value">{m['total_resources']}</div></div>
    <div class="funnel-arrow">→</div>
    <div class="funnel-box"><div class="funnel-label">到店</div><div class="funnel-value">{m['total_arrived']}</div></div>
    <div class="funnel-arrow">→</div>
    <div class="funnel-box"><div class="funnel-label">体验</div><div class="funnel-value">{sum(c['trial'] for c in m['coach_stats'])}</div></div>
    <div class="funnel-arrow">→</div>
    <div class="funnel-box"><div class="funnel-label">成交</div><div class="funnel-value">{m['total_deals']}</div></div>
  </div>
</div>"""

    # Section 5: 教练综合排行 (all)
    coaches = sorted(m["coach_stats"], key=lambda x: x["score"], reverse=True)
    coach_rows = "".join(
        f'<tr><td class="{rank_class(i)}">{i+1}</td><td>{c["coach"]}</td><td>{c["store"]}</td>'
        f'<td>{fmt_currency(c["revenue"])}</td><td>{c["hours"]}</td><td>{c["trial_rate"]}</td>'
        f'<td>{c["referrals"]}</td><td>{c["score"]:.1f}</td></tr>'
        for i, c in enumerate(coaches)
    )
    coach_table = f"""
<div class="card">
  <div class="card-title">教练综合排行</div>
  <table>
    <thead><tr><th>排名</th><th>教练</th><th>门店</th><th>业绩</th><th>课时</th><th>体验转化率</th><th>转介绍</th><th>综合评分</th></tr></thead>
    <tbody>{coach_rows}</tbody>
  </table>
</div>"""

    # Section 6: 体验课转化明细
    trial_rows = "".join(
        f"<tr><td>{r[0]}</td><td>{r[1]}</td><td>{r[2]}</td><td>{r[3]}</td><td>{r[4]}</td><td>{r[5]}</td><td>{r[6] if len(r) > 6 else ''}</td></tr>"
        for r in m["trial_conversion"]
    )
    trial_table = f"""
<div class="card">
  <div class="card-title">体验课转化明细</div>
  <table>
    <thead><tr><th>教练</th><th>门店</th><th>体验人数</th><th>成交人数</th><th>转化率</th><th>转介绍</th><th>备注</th></tr></thead>
    <tbody>{trial_rows}</tbody>
  </table>
</div>"""

    body = header + kpi + dual_progress + funnel + coach_table + trial_table
    html = html_page(f"LATTE 月报 {month_key}", body)

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    out = REPORTS_DIR / f"monthly_{month_key}.html"
    out.write_text(html, encoding="utf-8")
    print(f"Monthly report: {out}")
    return out


def main():
    build_weekly_report()
    build_monthly_report()


if __name__ == "__main__":
    main()
