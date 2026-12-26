# -*- coding: utf-8 -*-
"""好差评查询：单个用户实时读煤炉公开接口；客户列表读本地订单 + ``customer_ratings`` 缓存。"""

from typing import Literal, Optional

from fastapi import HTTPException

from ....db_manage.database import DatabaseManager
from ....use_mercari.customer_ratings import CUSTOMER_WHERE
from ....use_mercari.public_api import MercariPublicApiError
from ....use_mercari.user_reviews import fetch_user_profile, fetch_user_reviews, parse_user_id


def _failed(e: MercariPublicApiError) -> HTTPException:
    # 不用 5xx：Cloudflare 会换成自己的错误页，原因就看不到了
    if e.status == 404:
        return HTTPException(status_code=400, detail="该用户不存在或已注销")
    return HTTPException(status_code=400, detail=f"查询煤炉评价失败：{e}")


def user_profile(q: str):
    try:
        user_id = parse_user_id(q)
        return {"user_id": user_id, **fetch_user_profile(user_id)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except MercariPublicApiError as e:
        raise _failed(e)


def user_reviews(user_id: int, fame: Literal["bad", "good"] = "bad", cursor: Optional[int] = None):
    try:
        return fetch_user_reviews(str(user_id), fame, cursor)
    except MercariPublicApiError as e:
        raise _failed(e)


_CUSTOMER_FROM = f"""
    FROM (
        SELECT o.[customer_name] AS uid, COUNT(*) AS order_count, MAX(o.[purchase_time]) AS last_at,
               MAX(CASE WHEN o.[buyer_name] <> 'dont-use-this' THEN o.[buyer_name] END) AS buyer_name
        FROM [orders] o
        WHERE {CUSTOMER_WHERE}
        GROUP BY o.[customer_name]
    ) c
    LEFT JOIN [customer_ratings] r ON r.[user_id] = c.uid
"""

_CUSTOMER_SORTS = {
    "last_at": "COALESCE(c.last_at, 0)",
    "order_count": "c.order_count",
    "good": "COALESCE(r.[good], -1)",
    "bad": "COALESCE(r.[bad], -1)",
}


def list_customers(
    only_bad: bool = False,
    sort_by: Literal["last_at", "order_count", "good", "bad"] = "last_at",
    sort_order: Literal["asc", "desc"] = "desc",
    page: int = 1,
    page_size: int = 20,
):
    """``rated`` = 已读到好差评的客户数；后台还没读完时，有差评的客户可能不全。"""
    page = max(1, page)
    page_size = max(1, min(page_size, 100))
    db = DatabaseManager()
    total, rated, bad_total = db.execute_query(
        "SELECT COUNT(*), COUNT(r.[fetched_at]), "
        f"COALESCE(SUM(CASE WHEN r.[bad] > 0 THEN 1 ELSE 0 END), 0) {_CUSTOMER_FROM}"
    )[0]
    rows = db.execute_query(
        "SELECT c.uid, COALESCE(NULLIF(r.[name], ''), c.buyer_name), r.[avatar], r.[good], r.[bad], r.[status], "
        f"c.order_count, c.last_at {_CUSTOMER_FROM} "
        f"{'WHERE r.[bad] > 0' if only_bad else ''} "
        f"ORDER BY {_CUSTOMER_SORTS[sort_by]} {sort_order.upper()}, c.uid DESC LIMIT ? OFFSET ?",
        (page_size, (page - 1) * page_size),
    )
    keys = ("user_id", "name", "avatar", "good", "bad", "status", "order_count", "last_at")
    return {
        "total": int(total),
        "rated": int(rated),
        "bad_total": int(bad_total),
        "items": [dict(zip(keys, r)) for r in rows],
    }
