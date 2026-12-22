# -*- coding: utf-8 -*-
"""地区分析整页数据：一次请求返回地图、指标、配送时效、商品偏好、趋势（同一时刻的快照）。"""
import time
from typing import Any, Dict, Optional

from ....db_manage.database import DatabaseManager
from ...dashboard.units._common import resolve_range
from ...dashboard.units.kpi import earliest_purchase_ts
from ._filters import Filters
from .products import build_products
from .regions import (
    build_delivery,
    build_office_points,
    build_regions,
    build_totals,
    build_trend,
    fetch_rows,
)

_TZ_OFFSET_LIMIT_MIN = 14 * 60
_MIN_PREV_COVERAGE = 0.9


def _in_focus(f: Filters, r: Dict[str, Any]) -> bool:
    if f.municipality_code:
        return r["mcode"] == f.municipality_code
    if f.prefecture:
        return r["prefecture"] == f.prefecture
    return True


def _coverage(f: Filters, start_ts: Optional[int] = None, end_ts: Optional[int] = None) -> Dict[str, int]:
    """区间内（同样的平台 / 账号 / 归属人筛选）有运单号的已完成订单里，解析出地区的有几单。"""
    base, params = f.base(start_ts, end_ts)
    base = base.replace(" JOIN [delivery_destinations] d", " LEFT JOIN [delivery_destinations] d", 1)
    base = base.replace(" AND d.[prefecture] IS NOT NULL", "", 1)
    row = DatabaseManager().execute_query(
        f"""
        SELECT COUNT(*),
               SUM(CASE WHEN d.[prefecture] IS NOT NULL THEN 1 ELSE 0 END),
               SUM(CASE WHEN d.[id] IS NULL
                         OR (d.[municipality_code] IS NULL AND COALESCE(d.[failures], 0) < 3)
                        THEN 1 ELSE 0 END)
        {base} AND COALESCE(o.[tracking_no], '') <> ''
        """,
        tuple(params),
    )[0]
    return {"with_tracking": int(row[0] or 0), "resolved": int(row[1] or 0), "pending": int(row[2] or 0)}


def _comparable(cov: Dict[str, int]) -> bool:
    """上一周期能不能拿来比：配送履历只能查到约 100 天，更早的订单大多没有派送地区，
    拿那种残缺的上期当分母会算出虚假的增长。"""
    return cov["with_tracking"] > 0 and cov["resolved"] / cov["with_tracking"] >= _MIN_PREV_COVERAGE


def region_analysis_summary(
    start_ts: Optional[int] = None,
    end_ts: Optional[int] = None,
    all_time: bool = False,
    tz_offset_min: int = 0,
    platform: Optional[str] = None,
    seller_id: Optional[str] = None,
    owner_user_id: Optional[int] = None,
    prefecture: Optional[str] = None,
    municipality_code: Optional[str] = None,
):
    try:
        offset_min = int(tz_offset_min or 0)
    except (TypeError, ValueError):
        offset_min = 0
    if abs(offset_min) > _TZ_OFFSET_LIMIT_MIN:
        offset_min = 0
    if all_time:
        start_ts = earliest_purchase_ts() or start_ts
    rng = resolve_range(start_ts, end_ts, int(time.time()))
    f = Filters(
        start_ts=rng["start_ts"], end_ts=rng["end_ts"],
        platform=(platform or "").strip() or None,
        seller_id=(seller_id or "").strip() or None,
        owner_user_id=owner_user_id,
        prefecture=(prefecture or "").strip() or None,
        municipality_code=(municipality_code or "").strip() or None,
    )
    rows = fetch_rows(f)
    focus_rows = [r for r in rows if _in_focus(f, r)]
    # 「全部」没有上一周期；上期地区解析不全时同样不比较
    prev = (rng["prev_start_ts"], rng["prev_end_ts"])
    comparable = not all_time and _comparable(_coverage(f, *prev))
    prev_rows = [r for r in fetch_rows(f, *prev) if _in_focus(f, r)] if comparable else []
    return {
        "range": {**rng, "all_time": bool(all_time)},
        "focus": {"prefecture": f.prefecture, "municipality_code": f.municipality_code},
        "coverage": _coverage(f),
        "regions": build_regions(rows),
        "office_points": build_office_points(rows),
        "totals": build_totals(focus_rows),
        "previous_totals": build_totals(prev_rows) if comparable else None,
        "delivery": build_delivery(f, focus_rows),
        "products": build_products(f),
        "trend": build_trend(f, focus_rows, prev_rows, offset_min * 60),
    }
