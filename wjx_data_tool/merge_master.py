from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

from .config import DAILY_LEADS_DIR, MASTER_DIR, NEW_COURSE_LEADS_FILE, RAW_EXPORT_DIR, STORE_CONFIG
from .excel_utils import read_rows
from .logger import get_logger


logger = get_logger("wjx_merge_master")

MASTER_FILE = MASTER_DIR / "customer_questionnaire_master.xlsx"

# ──────────────────────────────────────────────
# 字段标准化映射（原始列名关键词 → 标准字段名）
# ──────────────────────────────────────────────
FIELD_MAP: list[tuple[re.Pattern, str]] = [
    (re.compile(r"提交答卷时间|提交时间|填写时间"), "提交时间"),
    (re.compile(r"来源|渠道|介绍人|推荐"), "来源渠道"),
    (re.compile(r"姓名|名字|称呼"), "姓名"),
    (re.compile(r"手机|电话|联系方式|微信号|微信"), "联系方式"),
    (re.compile(r"性别"), "性别"),
    (re.compile(r"年龄"), "年龄"),
    (re.compile(r"身高"), "身高cm"),
    (re.compile(r"体重"), "体重kg"),
    (re.compile(r"训练目标|健身目标|目标"), "训练目标"),
    (re.compile(r"身体情况|健康情况|身体状态"), "身体情况"),
    (re.compile(r"疼痛|伤病|受伤"), "疼痛/伤病"),
    (re.compile(r"门店|店铺|场馆"), "门店"),
    (re.compile(r"备注|其他"), "备注"),
]

# ──────────────────────────────────────────────
# 总表字段
# ──────────────────────────────────────────────
MASTER_HEADERS = [
    "导入日期", "来源文件", "问卷名称",
    "提交时间", "姓名", "联系方式", "性别", "年龄",
    "身高cm", "体重kg", "训练目标", "身体情况", "疼痛/伤病",
    "来源渠道", "门店", "备注",
]

# ──────────────────────────────────────────────
# 新课资源表字段（面向销售/跟进使用）
# ──────────────────────────────────────────────
LEADS_HEADERS = [
    "录入日期", "姓名", "联系方式", "性别", "年龄",
    "身高cm", "体重kg", "训练目标", "身体情况", "疼痛/伤病",
    "来源渠道", "门店", "提交时间", "来源问卷",
    "跟进状态", "备注",
]


def _get_store_name(qname: str) -> str | None:
    """根据问卷名称返回对应的店铺显示名称。"""
    for store_name, keyword in STORE_CONFIG.items():
        if keyword in qname:
            return store_name
    return None


def _normalize_header(raw: str) -> str:
    raw = (raw or "").strip()
    for pattern, standard in FIELD_MAP:
        if pattern.search(raw):
            return standard
    return raw


def _read_excel_rows(file_path: Path) -> list[dict]:
    """Read export file and return rows with standardized field names."""
    try:
        raw_rows = read_rows(file_path)
    except Exception as exc:
        logger.warning("无法读取文件 %s: %s", file_path, exc)
        return []
    result = []
    for row in raw_rows:
        if not any(v for v in row.values()):
            continue
        normalized = {_normalize_header(k): (str(v).strip() if v is not None else "") for k, v in row.items()}
        result.append(normalized)
    return result


def _dedup_key(record: dict) -> str:
    return f"{record.get('联系方式', '')}|{record.get('提交时间', '')}"


def _load_existing_keys(file_path: Path) -> set[str]:
    """Return set of dedup keys already in file (fast O(1) lookup)."""
    try:
        rows = read_rows(file_path)
    except Exception:
        return set()
    return {_dedup_key(r) for r in rows}


def _style_header_row(ws, header_row: int = 1):
    fill = PatternFill(start_color="1F6FEB", end_color="1F6FEB", fill_type="solid")
    font = Font(bold=True, color="FFFFFF", size=11)
    for cell in ws[header_row]:
        cell.fill = fill
        cell.font = font
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[header_row].height = 22


# ──────────────────────────────────────────────
# 公开接口
# ──────────────────────────────────────────────

def merge_customer_master(date_str: str | None = None) -> Path:
    """合并原始答卷文件到客户总表（去重），同时更新新课资源表。"""
    date_str = date_str or datetime.now().strftime("%Y-%m-%d")
    source_dir = RAW_EXPORT_DIR / date_str

    if not source_dir.exists():
        raise FileNotFoundError(f"原始导出目录不存在: {source_dir}")

    export_files = list(source_dir.glob("*.xlsx")) + list(source_dir.glob("*.xls"))
    if not export_files:
        raise FileNotFoundError(f"目录中没有 Excel 文件: {source_dir}")

    logger.info("扫描到 %d 个导出文件", len(export_files))
    import_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # ── 总表 ──
    if MASTER_FILE.exists():
        master_wb = load_workbook(MASTER_FILE)
        master_ws = master_wb.active
    else:
        master_wb = Workbook()
        master_ws = master_wb.active
        master_ws.title = "客户总表"
        master_ws.append(MASTER_HEADERS)
        _style_header_row(master_ws)

    existing_master_keys = _load_existing_keys(MASTER_FILE)

    # ── 新课资源表 ──
    if NEW_COURSE_LEADS_FILE.exists():
        leads_wb = load_workbook(NEW_COURSE_LEADS_FILE)
        leads_ws = leads_wb.active
    else:
        leads_wb = Workbook()
        leads_ws = leads_wb.active
        leads_ws.title = "新课资源"
        leads_ws.append(LEADS_HEADERS)
        _style_header_row(leads_ws)

    existing_leads_keys = _load_existing_keys(NEW_COURSE_LEADS_FILE)

    master_added = leads_added = skipped = 0
    # 收集本次新增记录，按店铺归类，用于写每日资源表
    new_records_by_store: dict[str, list[dict]] = defaultdict(list)

    for file_path in export_files:
        qname = file_path.stem
        records = _read_excel_rows(file_path)
        logger.info("  %-40s  %d 行", file_path.name, len(records))

        # 判断属于哪个店铺
        store_name = _get_store_name(qname)

        for rec in records:
            key = _dedup_key(rec)

            # 写入总表
            if key not in existing_master_keys:
                master_ws.append([
                    import_date, file_path.name, qname,
                    rec.get("提交时间", ""), rec.get("姓名", ""),
                    rec.get("联系方式", ""), rec.get("性别", ""),
                    rec.get("年龄", ""), rec.get("身高cm", ""),
                    rec.get("体重kg", ""), rec.get("训练目标", ""),
                    rec.get("身体情况", ""), rec.get("疼痛/伤病", ""),
                    rec.get("来源渠道", ""), rec.get("门店", ""),
                    rec.get("备注", ""),
                ])
                existing_master_keys.add(key)
                master_added += 1
                if store_name:
                    new_records_by_store[store_name].append(rec)
            else:
                skipped += 1

            # 写入汇总新课资源表
            if key not in existing_leads_keys:
                leads_ws.append([
                    import_date,
                    rec.get("姓名", ""),
                    rec.get("联系方式", ""),
                    rec.get("性别", ""),
                    rec.get("年龄", ""),
                    rec.get("身高cm", ""),
                    rec.get("体重kg", ""),
                    rec.get("训练目标", ""),
                    rec.get("身体情况", ""),
                    rec.get("疼痛/伤病", ""),
                    rec.get("来源渠道", ""),
                    rec.get("门店", ""),
                    rec.get("提交时间", ""),
                    qname,
                    "",   # 跟进状态（留空，手动填写）
                    rec.get("备注", ""),
                ])
                existing_leads_keys.add(key)
                leads_added += 1

    master_wb.save(MASTER_FILE)
    leads_wb.save(NEW_COURSE_LEADS_FILE)

    logger.info("客户总表: 新增 %d 行，重复跳过 %d 行 → %s", master_added, skipped, MASTER_FILE)
    logger.info("新课资源表: 新增 %d 行 → %s", leads_added, NEW_COURSE_LEADS_FILE)

    # 顺便刷新月度统计
    monthly_path = build_monthly_stats()
    logger.info("月度统计已更新 → %s", monthly_path)

    # 按店铺写每日资源新增表
    write_daily_leads_by_store(new_records_by_store, date_str)

    return NEW_COURSE_LEADS_FILE


# ──────────────────────────────────────────────
# 每日资源新增表（按店铺分文件，按日追加）
# ──────────────────────────────────────────────

DAILY_LEADS_HEADERS = [
    "日期", "姓名", "联系方式", "性别", "年龄",
    "身高cm", "体重kg", "训练目标", "身体情况", "疼痛/伤病",
    "来源渠道", "门店", "提交时间", "来源问卷",
]


def write_daily_leads_by_store(records_by_store: dict[str, list[dict]], date_str: str) -> list[Path]:
    """
    将本次新增记录按店铺分别追加写入各店铺的每日资源新增表。
    文件路径：data/master/每日资源/{店铺名}.xlsx
    每行对应一条新增客户，日期列记录采集日期。
    所有 STORE_CONFIG 中的店铺都会确保文件存在（当日 0 条时不写数据行，但文件/表头会创建）。
    """
    from .config import STORE_CONFIG

    # 确保所有配置店铺都出现在字典中（即使当天 0 条）
    all_stores = {store: records_by_store.get(store, []) for store in STORE_CONFIG}

    saved = []
    for store_name, records in all_stores.items():
        file_path = DAILY_LEADS_DIR / f"{store_name}.xlsx"
        if file_path.exists():
            wb = load_workbook(file_path)
            ws = wb.active
        else:
            wb = Workbook()
            ws = wb.active
            ws.title = "每日资源"
            ws.append(DAILY_LEADS_HEADERS)
            _style_header_row(ws)

        for rec in records:
            ws.append([
                date_str,
                rec.get("姓名", ""),
                rec.get("联系方式", ""),
                rec.get("性别", ""),
                rec.get("年龄", ""),
                rec.get("身高cm", ""),
                rec.get("体重kg", ""),
                rec.get("训练目标", ""),
                rec.get("身体情况", ""),
                rec.get("疼痛/伤病", ""),
                rec.get("来源渠道", ""),
                rec.get("门店", ""),
                rec.get("提交时间", ""),
                rec.get("问卷名称", ""),
            ])

        wb.save(file_path)
        if records:
            logger.info("每日资源表 [%s]: 新增 %d 行 → %s", store_name, len(records), file_path)
        else:
            logger.info("每日资源表 [%s]: 今日 0 条新增，文件已就绪 → %s", store_name, file_path)
        saved.append(file_path)

    return saved


# ──────────────────────────────────────────────
# 月度统计
# ──────────────────────────────────────────────

MONTHLY_STATS_FILE = MASTER_DIR / "monthly_stats.xlsx"

MONTHLY_HEADERS = [
    "年月", "问卷名称", "新增客户数", "女", "男", "性别未填",
    "平均年龄", "常见训练目标TOP3", "常见身体问题TOP3",
]


def _top3(values: list[str]) -> str:
    filtered = [v for v in values if v.strip()]
    if not filtered:
        return ""
    c = Counter(filtered)
    return " / ".join(f"{k}({v})" for k, v in c.most_common(3))


def _avg(nums: list) -> str:
    valid = []
    for v in nums:
        try:
            valid.append(float(str(v).replace("岁", "").strip()))
        except Exception:
            pass
    return f"{sum(valid)/len(valid):.1f}" if valid else ""


def build_monthly_stats(source_file: Path | None = None) -> Path:
    """从客户总表重新计算月度统计，覆盖写入 monthly_stats.xlsx。"""
    source_file = source_file or MASTER_FILE
    if not source_file.exists():
        logger.warning("总表不存在，跳过月度统计: %s", source_file)
        return MONTHLY_STATS_FILE

    wb_src = load_workbook(source_file, data_only=True, read_only=True)
    ws_src = wb_src.active
    src_rows = list(ws_src.iter_rows(values_only=True))
    if not src_rows:
        return MONTHLY_STATS_FILE

    hdrs = [str(c) if c else "" for c in src_rows[0]]
    idx = {h: i for i, h in enumerate(hdrs)}

    # group by (年月, 问卷名称)
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for row in src_rows[1:]:
        ts = str(row[idx.get("提交时间", -1)] or "") if idx.get("提交时间") is not None else ""
        ym = ts[:7] if len(ts) >= 7 else str(row[idx.get("导入日期", 0)] or "")[:7]
        qname = str(row[idx.get("问卷名称", 1)] or "")
        if not ym:
            continue
        rec = {h: row[i] for h, i in idx.items() if i < len(row)}
        groups[(ym, qname)].append(rec)

    wb_out = Workbook()
    ws_out = wb_out.active
    ws_out.title = "月度统计"
    ws_out.append(MONTHLY_HEADERS)
    _style_header_row(ws_out)

    for (ym, qname), recs in sorted(groups.items()):
        genders = [str(r.get("性别", "") or "") for r in recs]
        ws_out.append([
            ym, qname, len(recs),
            genders.count("女"), genders.count("男"),
            sum(1 for g in genders if g not in ("女", "男")),
            _avg([r.get("年龄") for r in recs]),
            _top3([str(r.get("训练目标", "") or "") for r in recs]),
            _top3([str(r.get("身体情况", "") or "") + " " + str(r.get("疼痛/伤病", "") or "") for r in recs]),
        ])

    wb_out.save(MONTHLY_STATS_FILE)
    return MONTHLY_STATS_FILE
