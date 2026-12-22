# -*- coding: utf-8 -*-
"""游戏类型分析整页数据：各游戏指标 + 月度走势 + 库存，以及焦点游戏（不选 = 全部）的商品构成。"""
import json
import time
from datetime import datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional

from ....db_manage.database import DatabaseManager
from ...dashboard.units._common import resolve_range
from ...dashboard.units.kpi import earliest_purchase_ts
from ._rows import Filters, fetch_rows, stock_by_category

_TZ_OFFSET_LIMIT_MIN = 14 * 60
_TOP_ITEMS = 20
_TOP_TYPES = 10


def _metrics(rows: Iterable[Dict[str, Any]]) -> Dict[str, int]:
    orders, qty, amount, net = set(), 0, 0, 0.0
    for r in rows:
        orders.add(r["order_no"])
        qty += r["qty"]
        amount += r["amount"]
        net += r["net"]
    return {
        "orders": len(orders), "qty": qty, "amount": amount, "net_income": round(net),
        "avg_price": round(amount / qty) if qty else 0,
    }


def _group(rows: Iterable[Dict[str, Any]], key) -> Dict[Any, List[Dict[str, Any]]]:
    out: Dict[Any, List[Dict[str, Any]]] = {}
    for r in rows:
        out.setdefault(key(r), []).append(r)
    return out


def _month(ts: int, tz_offset_sec: int) -> str:
    return (datetime(1970, 1, 1) + timedelta(seconds=ts + tz_offset_sec)).strftime("%Y-%m")


def _month_range(first: str, last: str) -> List[str]:
    """首尾之间逐月列出，没有成交的月份也占位。"""
    y, m = int(first[:4]), int(first[5:])
    out = []
    while f"{y:04d}-{m:02d}" <= last:
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def _build_games(rows, prev_rows, stock: Dict[int, int], months: List[str], tz_sec: int,
                 days: int) -> List[Dict[str, Any]]:
    names = {
        int(cid): (str(name or ""), str(company or ""))
        for cid, name, company in DatabaseManager().execute_query(
            "SELECT [id], [name], [company] FROM [categories]") or []
    }
    cur, prev = _group(rows, lambda r: r["category_id"]), _group(prev_rows, lambda r: r["category_id"])
    games = []
    for cid in set(cur) | set(prev) | {c for c, q in stock.items() if q > 0}:
        group = cur.get(cid, [])
        m = _metrics(group)
        by_month = {k: _metrics(v) for k, v in _group(group, lambda r: _month(r["pt"], tz_sec)).items()}
        qty_left = stock.get(cid, 0)
        name, company = names.get(cid, ("", ""))
        games.append({
            "category_id": cid, "name": name, "company": company, **m,
            "previous": _metrics(prev.get(cid, [])),
            "stock": qty_left,
            # 按本期的售出速度，现有库存还能卖多少天；本期没卖出就算不出
            "stock_days": round(qty_left * days / m["qty"]) if m["qty"] else None,
            "months": [by_month.get(k) or _metrics([]) for k in months],
        })
    games.sort(key=lambda g: (-g["amount"], -g["stock"]))
    return games


def _build_types(rows) -> List[Dict[str, Any]]:
    names = {
        str(mid): str(name or "") for mid, name in DatabaseManager().execute_query(
            "SELECT [mapping_id], [product_type] FROM [product_type_category_mappings]") or []
    }
    lines = [r for r in rows if r["qty"]]
    total = sum(r["qty"] for r in lines)
    out = [
        {"product_type_id": tid or None, "name": names.get(tid, ""), **m, "share": round(m["qty"] / total, 4)}
        for tid, m in ((t, _metrics(g)) for t, g in _group(lines, lambda r: r["product_type_id"]).items())
    ]
    out.sort(key=lambda x: (-x["qty"], -x["amount"]))
    return out[:_TOP_TYPES]


def _first_image(images_json: Any) -> str:
    try:
        imgs = json.loads(images_json or "[]")
    except (TypeError, ValueError):
        return ""
    return str(imgs[0]) if isinstance(imgs, list) and imgs else ""


def _build_items(rows) -> List[Dict[str, Any]]:
    groups = _group((r for r in rows if r["inventory_id"] is not None),
                    lambda r: (r["archived"], r["inventory_id"]))
    top = sorted(((k, _metrics(g)) for k, g in groups.items()),
                 key=lambda kv: (-kv[1]["qty"], -kv[1]["amount"]))[:_TOP_ITEMS]
    # 归档商品（重新盘库前的货）在 inventory_old，两张表的 id 会撞号，分开查
    info: Dict[tuple, tuple] = {}
    for archived, table in ((0, "inventory"), (1, "inventory_old")):
        ids = [k[1] for k, _ in top if k[0] == archived]
        if ids:
            for iid, name, images in DatabaseManager().execute_query(
                f"SELECT [id], [name], [images_json] FROM [{table}] WHERE [id] IN ({','.join('?' * len(ids))})",
                tuple(ids),
            ) or []:
                info[(archived, int(iid))] = (str(name or ""), _first_image(images))
    out = []
    for key, m in top:
        name, image = info.get(key, ("", ""))
        out.append({"inventory_id": key[1], "archived": bool(key[0]), "name": name, "image": image, **m})
    return out


def game_analysis_summary(
    start_ts: Optional[int] = None,
    end_ts: Optional[int] = None,
    all_time: bool = False,
    tz_offset_min: int = 0,
    platform: Optional[str] = None,
    seller_id: Optional[str] = None,
    owner_user_id: Optional[int] = None,
    category_id: Optional[int] = None,
):
    """``category_id`` = 焦点游戏（0 = 未分类），只收窄商品类型与热销商品两块。"""
    tz_sec = tz_offset_min * 60 if abs(tz_offset_min) <= _TZ_OFFSET_LIMIT_MIN else 0
    if all_time:
        start_ts = earliest_purchase_ts() or start_ts
    rng = resolve_range(start_ts, end_ts, int(time.time()))
    f = Filters(
        platform=(platform or "").strip() or None,
        seller_id=(seller_id or "").strip() or None,
        owner_user_id=owner_user_id if owner_user_id and owner_user_id > 0 else None,
    )
    rows = fetch_rows(f, rng["start_ts"], rng["end_ts"])
    # 「全部」没有可比的上一周期
    prev_rows = [] if all_time else fetch_rows(f, rng["prev_start_ts"], rng["prev_end_ts"])
    used = [_month(r["pt"], tz_sec) for r in rows]
    months = _month_range(min(used), max(used)) if used else []
    focus_rows = rows if category_id is None else [r for r in rows if r["category_id"] == category_id]
    return {
        "range": {**rng, "all_time": all_time},
        "totals": _metrics(rows),
        "previous_totals": None if all_time else _metrics(prev_rows),
        "months": months,
        "games": _build_games(rows, prev_rows, stock_by_category(f.owner_user_id), months, tz_sec, rng["days"]),
        "types": _build_types(focus_rows),
        "items": _build_items(focus_rows),
    }
