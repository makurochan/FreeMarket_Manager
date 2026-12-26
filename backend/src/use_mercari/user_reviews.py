# -*- coding: utf-8 -*-
"""煤炉用户的主页信息与收到的好评 / 差评（公开接口，匿名即可，见 ``public_api``）。

网页的評価一覧只取最近 100 条再在前端分好评 / 差评，所以老差评在网页上看不到。
``/reviews/history`` 本身支持 ``fame`` 筛选与翻页，这里按类型单独查，不受那 100 条限制：

- 每页最多 100 条；下一页传 ``max_pager_id`` = 本页最后一条的 ``pager_id``；
- ``subject`` 是**被评价的这个人**在那笔交易里的身份（buyer = 他是买家）；
- ``created`` 只精确到月（日本时间当月 1 日 0 点），与网页显示的一致。
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from .public_api import public_get

_JST = timezone(timedelta(hours=9))
_PAGE_SIZE = 100
_USER_URL_RE = re.compile(r"/user/(?:profile|reviews)/(\d+)")

def parse_user_id(text: str) -> str:
    """用户 ID / 主页链接 / 评价页链接 → 用户 ID；认不出抛 ``ValueError``。"""
    s = str(text or "").strip()
    m = _USER_URL_RE.search(s)
    if m:
        return m.group(1)
    if s.isascii() and s.isdigit():
        return s
    raise ValueError("请输入煤炉用户 ID（纯数字）或主页链接")


def fetch_user_profile(user_id: str) -> Dict[str, Any]:
    """用户主页信息；用户不存在时抛 ``MercariPublicApiError``（status 404）。"""
    d = public_get("/users/get_profile", {"user_id": user_id, "_user_format": "profile"}).get("data") or {}
    ratings = d.get("ratings") or {}
    return {
        "name": str(d.get("name") or ""),
        "avatar": str(d.get("photo_thumbnail_url") or ""),
        "good": ratings.get("good"),
        "bad": ratings.get("bad"),
        "num_sell_items": d.get("num_sell_items"),
        "registered_at": d.get("created"),
    }


def _month(ts: Any) -> str:
    return datetime.fromtimestamp(int(ts), _JST).strftime("%Y-%m") if ts else ""


def fetch_user_reviews(user_id: str, fame: str, cursor: Optional[int] = None) -> Dict[str, Any]:
    """一页评价，新的在前。``next_cursor`` 为空 = 没有更早的了。"""
    params: Dict[str, Any] = {
        "user_id": user_id,
        "subject": "seller,buyer",
        "fame": fame,
        "limit": _PAGE_SIZE,
    }
    if cursor:
        params["max_pager_id"] = cursor
    body = public_get("/reviews/history", params)
    rows = body.get("data") or []
    has_next = bool((body.get("meta") or {}).get("has_next")) and bool(rows)
    return {
        "items": [
            {
                "id": r.get("pager_id"),
                "role": str(r.get("subject") or ""),
                "message": str(r.get("message") or ""),
                "month": _month(r.get("created")),
                "reviewer_id": str((r.get("user") or {}).get("id") or ""),
                "reviewer_name": str((r.get("user") or {}).get("name") or ""),
                "reviewer_avatar": str((r.get("user") or {}).get("photo_thumbnail_url") or ""),
            }
            for r in rows
        ],
        "next_cursor": rows[-1].get("pager_id") if has_next else None,
    }
