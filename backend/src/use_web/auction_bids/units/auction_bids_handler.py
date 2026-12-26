# -*- coding: utf-8 -*-
"""拍卖出价历史：本店拍卖商品列表（读本地在售表）+ 单件出价历史（实时查煤炉公开接口）。"""

from datetime import datetime

from fastapi import HTTPException

from ....db_manage.database import DatabaseManager
from ....use_mercari.auction_bids import (
    AuctionNotFound,
    first_thumbnail,
    fetch_auction_history,
    local_auction_info,
)
from ....use_mercari.public_api import MercariPublicApiError

db = DatabaseManager()

_AUCTION_WHERE = (
    "COALESCE(o.[platform], 'mercari') = 'mercari' "
    "AND o.[auction_info_json] IS NOT NULL AND o.[auction_info_json] <> ''"
)


def _deadline_ts(raw):
    try:
        return int(datetime.fromisoformat(str(raw).replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


def list_auction_items(page: int = 1, page_size: int = 20):
    """本店拍卖过的商品，新的在前。已结束的（在售表里已软删）也列出来：成交后才最需要回头看出价人。"""
    page = max(1, page)
    page_size = max(1, min(page_size, 100))
    total = db.execute_query(f"SELECT COUNT(*) FROM [on_sale_items] o WHERE {_AUCTION_WHERE}")[0][0]
    rows = db.execute_query(
        "SELECT o.[item_id], o.[name], o.[thumbnails], o.[auction_info_json], o.[is_delete], "
        "(SELECT MAX(a.[account_name]) FROM [shop_accounts] a WHERE a.[seller_id] = o.[seller_id]) "
        f"FROM [on_sale_items] o WHERE {_AUCTION_WHERE} ORDER BY o.[id] DESC LIMIT ? OFFSET ?",
        (page_size, (page - 1) * page_size),
    )
    items = []
    for item_id, name, thumbnails, info_json, is_delete, account_name in rows:
        info = local_auction_info(info_json)
        items.append(
            {
                "item_id": item_id,
                "name": name,
                "thumbnail": first_thumbnail(thumbnails),
                "account_name": account_name,
                "initial_price": info.get("initial_price"),
                "deadline": _deadline_ts(info.get("bid_deadline")),
                "ended": bool(is_delete),
            }
        )
    return {"total": total, "items": items}


def auction_history(q: str):
    try:
        return fetch_auction_history(q)
    except AuctionNotFound as e:
        raise HTTPException(status_code=400, detail=str(e))
    except MercariPublicApiError as e:
        # 不用 502：Cloudflare 会把 5xx 换成自己的错误页，原因就看不到了
        raise HTTPException(status_code=400, detail=f"查询煤炉出价历史失败：{e}")
