# -*- coding: utf-8 -*-
"""煤炉拍卖的出价历史：谁出的价、出了多少、这个人的评价如何。

数据来自 ``jp.mercari.com/auction/{item_id}/{auction_id}/history`` 背后的公开接口
（``public_api``，匿名即可）：

- ``/v2/auctionsBff/{auction_id}/bidDetails``：逐条出价。昵称是打码的（``R**N``），
  但 ``bidderId`` 是明文，主页地址就是 ``/user/profile/{bidderId}``；每页最多 100 条；
- ``/users/get_profile``：按 bidderId 取完整昵称、好评 / 差评数、出品数、注册时间；
- ``/items/get``：由商品 ID 查出拍卖 ID。商品已被删除时返回 403，这时用本地在售记录里
  存的拍卖 ID——拍卖本身的出价历史仍然查得到。
"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from ..db_manage.models.on_sale_items.on_sale_item import OnSaleItemModel
from .public_api import MercariPublicApiError, public_get
from .user_reviews import fetch_user_profile

_PAGE_SIZE = 100
_MAX_PAGES = 50
_AUCTION_URL_RE = re.compile(r"/auction/(m\d+)/(\d+)", re.I)
_ITEM_ID_RE = re.compile(r"(?<![0-9a-z])m\d{6,}(?!\d)", re.I)


class AuctionNotFound(ValueError):
    """输入认不出商品，或该商品查不到拍卖。"""


def parse_query(text: str) -> Tuple[str, str]:
    """商品 ID / 商品页链接 / 出价历史页链接 → ``(item_id, auction_id)``，后者可能为空。"""
    s = str(text or "").strip()
    m = _AUCTION_URL_RE.search(s)
    if m:
        return m.group(1).lower(), m.group(2)
    m = _ITEM_ID_RE.search(s)
    if m:
        return m.group(0).lower(), ""
    raise AuctionNotFound("请输入煤炉商品 ID（m 开头）或商品链接")


def _to_int(v: Any) -> Optional[int]:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _money(v: Any) -> Optional[int]:
    return _to_int(v.get("units")) if isinstance(v, dict) else None


def _ts(v: Any) -> Optional[int]:
    """``2026-12-26T11:41:21.331794Z`` → Unix 秒（小数位数不固定，直接截掉）。"""
    s = str(v or "")
    if len(s) < 19:
        return None
    try:
        return int(datetime.fromisoformat(s[:19] + "+00:00").timestamp())
    except ValueError:
        return None


def _local_item(item_id: str) -> Dict[str, Any]:
    rows = OnSaleItemModel.find_all_by_item_id(item_id)
    return rows[0] if rows else {}


def first_thumbnail(raw: Any) -> str:
    try:
        arr = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return ""
    return str(arr[0]) if isinstance(arr, list) and arr else ""


def local_auction_info(raw: Any) -> Dict[str, Any]:
    """``on_sale_items.auction_info_json`` → dict（解析不出返回空）。"""
    try:
        info = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        return {}
    return info if isinstance(info, dict) else {}


def _fetch_bids(auction_id: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    token = ""
    for _ in range(_MAX_PAGES):
        body = public_get(
            f"/v2/auctionsBff/{auction_id}/bidDetails",
            {
                "appVersion": 0,
                "platform": "WEB",
                "auctionId": auction_id,
                "pageToken": token,
                "pageSize": _PAGE_SIZE,
                "parent": f"auctions/{auction_id}",
            },
        )
        for row in body.get("auctionBidDetails") or []:
            bid, info = row.get("bid") or {}, row.get("bidderInfo") or {}
            out.append(
                {
                    "bid_id": str(bid.get("bidId") or ""),
                    "bidder_id": str(bid.get("bidderId") or info.get("bidderId") or ""),
                    "masked_name": str(info.get("username") or ""),
                    "avatar": str(info.get("thumbnailUri") or ""),
                    "price": _money(bid.get("bidPrice")),
                    "created_at": _ts(bid.get("createTime")),
                }
            )
        token = str(body.get("nextPageToken") or "")
        if not token:
            break
    return out


def _fetch_profile(bidder_id: str) -> Dict[str, Any]:
    """用户主页信息。取不到不影响出价列表；404 = 该账号已不存在，这本身就是要看的信息。"""
    try:
        profile = fetch_user_profile(bidder_id)
    except MercariPublicApiError as e:
        return {"profile_status": "missing" if e.status == 404 else "error"}
    # 头像用出价记录里那份
    profile.pop("avatar")
    return {"profile_status": "ok", **profile}


def _summarize_bidders(bids: List[Dict[str, Any]], winner_id: str) -> List[Dict[str, Any]]:
    """逐条出价 → 每人一行，按各自最高出价从高到低。"""
    by_id: Dict[str, Dict[str, Any]] = {}
    for b in bids:
        p = by_id.setdefault(
            b["bidder_id"],
            {
                "bidder_id": b["bidder_id"],
                "masked_name": b["masked_name"],
                "avatar": b["avatar"],
                "bid_count": 0,
                "highest_price": 0,
                "last_bid_at": 0,
                "is_winner": bool(winner_id) and b["bidder_id"] == winner_id,
            },
        )
        p["bid_count"] += 1
        p["highest_price"] = max(p["highest_price"], b["price"] or 0)
        p["last_bid_at"] = max(p["last_bid_at"], b["created_at"] or 0)
    people = sorted(by_id.values(), key=lambda p: -p["highest_price"])
    if people:
        with ThreadPoolExecutor(max_workers=4) as pool:
            for p, profile in zip(people, pool.map(_fetch_profile, [p["bidder_id"] for p in people])):
                p.update(profile)
    return people


def fetch_auction_history(query: str) -> Dict[str, Any]:
    item_id, auction_id = parse_query(query)
    local = _local_item(item_id)
    item: Dict[str, Any] = {}
    item_error: Optional[MercariPublicApiError] = None
    try:
        item = public_get("/items/get", {"id": item_id, "include_auction": "true"}).get("data") or {}
    except MercariPublicApiError as e:
        item_error = e
    if not auction_id:
        auction_id = str(
            (item.get("auction_info") or {}).get("id")
            or local_auction_info(local.get("auction_info_json")).get("id")
            or ""
        )
    if not auction_id:
        if item_error is None:
            raise AuctionNotFound(f"{item_id} 不是拍卖商品")
        if item_error.status in (400, 403, 404):
            raise AuctionNotFound(f"{item_id} 查不到：{item_error}")
        raise item_error

    auction = public_get(
        f"/v2/auctions/{auction_id}",
        {"appVersion": 0, "platform": "WEB", "view": "AUCTION_VIEW_FULL"},
    )
    bids = _fetch_bids(auction_id)
    return {
        "item_id": item_id,
        "auction_id": auction_id,
        "name": str(item.get("name") or local.get("name") or ""),
        "thumbnail": first_thumbnail(item.get("thumbnails") or local.get("thumbnails")),
        "state": str(auction.get("state") or ""),
        "initial_price": _money(auction.get("initialPrice")),
        "highest_price": _money(auction.get("highestBid")),
        "total_bids": _to_int(auction.get("totalBids")) or 0,
        "started_at": _ts(auction.get("startTime")),
        # 竞拍中 finishTime 为空，预定截止时刻在 bidDeadlineTime；结束后反过来
        "finished_at": _ts(auction.get("finishTime") or auction.get("bidDeadlineTime")),
        "bidders": _summarize_bidders(bids, str(auction.get("winnerId") or "")),
        "bids": bids,
    }
