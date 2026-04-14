"""
wjx_matcher.py — 问卷星客户匹配工具

在体验课记录或报单信息产生时，与问卷星 master 全量数据比对，
判断该客户是否已经提交过问卷（即来自问卷渠道）。

匹配优先级：
  1. 电话号码（去除非数字字符后精确匹配）
  2. 姓名（精确匹配）
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from openpyxl import load_workbook

MASTER_FILE = (
    Path(__file__).resolve().parent
    / "wjx_data_tool" / "data" / "master" / "customer_questionnaire_master.xlsx"
)

# 运行期缓存，避免重复读文件
_CACHE: list[dict] | None = None


def _load_master() -> list[dict]:
    global _CACHE
    if _CACHE is not None:
        return _CACHE
    if not MASTER_FILE.exists():
        _CACHE = []
        return _CACHE
    wb = load_workbook(MASTER_FILE, read_only=True, data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    wb.close()
    if not rows:
        _CACHE = []
        return _CACHE
    headers = [str(c).strip() if c is not None else "" for c in rows[0]]
    _CACHE = [
        {headers[i]: row[i] for i in range(min(len(headers), len(row)))}
        for row in rows[1:]
        if any(v is not None for v in row)
    ]
    return _CACHE


def reload_master() -> None:
    """强制重新加载 master 文件（每日工作流拉取新数据后调用）。"""
    global _CACHE
    _CACHE = None


def _norm_phone(value: object) -> str:
    return re.sub(r"\D", "", str(value or ""))


def _norm_name(value: object) -> str:
    return str(value or "").strip()


def match_customer(
    phone: str | None,
    name: str | None,
) -> Optional[dict]:
    """
    在问卷星 master 中查找客户。

    返回匹配到的第一条记录 dict，或 None（未找到）。
    """
    records = _load_master()
    p = _norm_phone(phone)
    n = _norm_name(name)

    # 1. 电话匹配（精确）
    if p:
        for r in records:
            if _norm_phone(r.get("联系方式")) == p:
                return r

    # 2. 姓名匹配（精确）
    if n:
        for r in records:
            if _norm_name(r.get("姓名")) == n:
                return r

    return None


def match_summary(phone: str | None, name: str | None) -> str:
    """
    返回人类可读的匹配结论，供日志和任务结果使用。

    例：
      "✓ 问卷已有记录 | 姓名: 陈圆圆 | 渠道: 大众点评 | 门店: LATTE拿铁运动艺术空间 | 提交: 2026-03-10"
      "✗ 问卷无记录（首次到访或非问卷渠道）"
    """
    r = match_customer(phone, name)
    if r is None:
        return "✗ 问卷无记录（首次到访或非问卷渠道）"

    parts = ["✓ 问卷已有记录"]
    if r.get("姓名"):
        parts.append(f"姓名: {r['姓名']}")
    if r.get("联系方式"):
        parts.append(f"电话: {r['联系方式']}")
    if r.get("来源渠道"):
        parts.append(f"渠道: {r['来源渠道']}")
    if r.get("门店"):
        parts.append(f"门店: {r['门店']}")
    submit = r.get("提交时间") or r.get("导入日期")
    if submit:
        parts.append(f"提交: {str(submit)[:10]}")
    return " | ".join(parts)


def total_count() -> int:
    """返回 master 中的总问卷条数。"""
    return len(_load_master())
