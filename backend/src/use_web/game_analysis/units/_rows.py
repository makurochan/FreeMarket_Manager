# -*- coding: utf-8 -*-
"""游戏类型分析的取数口径：区间内未取消的订单，逐条出库明细归到商品的游戏分类。

- 订单范围与系统概览一致：按 ``purchase_time``、只排除 ``cancelled``。不能只算已完成——近两周的单
  多数还没走完，只看完成的话本期永远比上期少。平台 / 账号 / 归属人复用订单页的筛选。
- 金额取明细上已持久化的 ``ratio_price``（订单金额按明细分摊），到手金额按同比例拆。订单金额里
  没分摊到任何明细的部分归「未分类」，这样各游戏之和 == 系统概览的成交额。
- 分类 id 0 = 未分类（商品没设游戏分类，或明细没绑到商品）。
"""
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from ....db_manage.database import DatabaseManager
from ....db_manage.models.orders.order import OrderModel
from ....db_manage.models.orders.order_outbound_line import LINE_INVENTORY_JOINS, OWNER_SQL, inv_col

UNCATEGORIZED = 0


@dataclass
class Filters:
    platform: Optional[str] = None
    seller_id: Optional[str] = None
    owner_user_id: Optional[int] = None


def fetch_rows(f: Filters, start_ts: int, end_ts: int) -> List[Dict[str, Any]]:
    """每条明细一行；没分摊出去的订单余额另补一行（qty=0、inventory_id=None）。"""
    base, params = OrderModel._build_list_filter(
        start_ts=start_ts, end_ts=end_ts, owner_user_id=f.owner_user_id,
        platform=f.platform, seller_id=f.seller_id, time_field="purchase",
    )
    joins = f" LEFT JOIN [order_outbound_lines] l ON l.[order_no] = o.[order_no] {LINE_INVENTORY_JOINS} "
    # 只换第一个 WHERE：按归属人筛选时子查询里还有一个
    base = base.replace("WHERE", joins + "WHERE", 1) + " AND COALESCE(o.[status], '') <> 'cancelled'"
    if f.owner_user_id:
        base += f" AND {OWNER_SQL} = ?"
        params.append(f.owner_user_id)
    raw = DatabaseManager().execute_query(
        f"""
        SELECT o.[order_no], o.[purchase_time], COALESCE(o.[amount], 0), COALESCE(o.[net_income], 0),
               l.[id], l.[inventory_id], COALESCE(l.[inventory_archived], 0),
               COALESCE(l.[quantity], 1), COALESCE(l.[ratio_price], 0),
               {inv_col("category_id")}, {inv_col("product_type_id")}
        {base}
        """,
        tuple(params),
    )
    out: List[Dict[str, Any]] = []
    orders: Dict[str, Dict[str, Any]] = {}
    for ono, pt, amount, net, line_id, iid, archived, qty, ratio, cat, ptype in raw or []:
        amount, net, ratio = int(amount), int(net), int(ratio)
        o = orders.setdefault(str(ono), {"pt": int(pt or 0), "amount": amount, "net": net, "left": amount})
        if line_id is None:
            continue
        o["left"] -= ratio
        out.append({
            "order_no": str(ono), "pt": o["pt"], "category_id": int(cat or UNCATEGORIZED),
            "inventory_id": int(iid) if iid is not None else None, "archived": int(archived),
            "product_type_id": str(ptype) if ptype not in (None, "") else "",
            "qty": int(qty), "amount": ratio, "net": net * ratio / amount if amount > 0 else 0.0,
        })
    if not f.owner_user_id:
        seen = {r["order_no"] for r in out}
        for ono, o in orders.items():
            if o["left"] > 0 or ono not in seen:
                left = max(0, o["left"])
                out.append({
                    "order_no": ono, "pt": o["pt"], "category_id": UNCATEGORIZED,
                    "inventory_id": None, "archived": 0, "product_type_id": "",
                    "qty": 0, "amount": left,
                    "net": o["net"] * left / o["amount"] if o["amount"] > 0 else 0.0,
                })
    return out


def stock_by_category(owner_user_id: Optional[int]) -> Dict[int, int]:
    """各游戏现有库存件数（组合商品不计：它的件数来自成分商品）。

    同一商品的批次可能分属多个所有人，按归属人看时逐批次判断；没有批次行的商品用商品自己的数量。
    """
    sql = """
        SELECT COALESCE(p.[category_id], 0), COALESCE(SUM(COALESCE(b.[quantity], p.[quantity], 0)), 0)
        FROM [inventory] p
        LEFT JOIN [inventory_batches] b ON b.[inventory_id] = p.[id]
        WHERE COALESCE(p.[is_delete], 0) = 0 AND COALESCE(p.[is_combined], 0) = 0
    """
    params: tuple = ()
    if owner_user_id:
        sql += " AND COALESCE(b.[owner_user_id], p.[owner_user_id]) = ?"
        params = (owner_user_id,)
    rows = DatabaseManager().execute_query(sql + " GROUP BY COALESCE(p.[category_id], 0)", params)
    return {int(c): int(q or 0) for c, q in rows or []}
