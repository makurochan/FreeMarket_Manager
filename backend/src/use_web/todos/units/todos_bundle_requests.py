# -*- coding: utf-8 -*-
"""待办页里的「合并购买」：与降价请求一样，读时从 ``notifications`` 并进待办列表，不落 ``todo_items``
（理由见 ``todos_price_offers``：待办接口不返回它，落表会被缺席软删删掉）。

煤炉 ``BundleRequestCreated``（请求 id 在 ``intent_json.extra.bundle_id``）/ 雅虎 ``Yahoo:goere``
（在 ``args_json.url`` 的 App 深链里）。**一个请求一行**，通知不带金额与商品，打开过处理弹窗的
从 ``bundle_purchase_requests`` 补上。

**完成口径**（``is_delete`` 现算）：过了 24 小时回答期限，或本地已记下终态。煤炉的 ``APPROVED``
不算终态——接口返回它时请求仍可能待处理，与处理弹窗 / ``bundle_purchase_decide`` 同口径。
"""

import json
import re
import time
from typing import Any, Dict, List, Optional

from ....db_manage.database import DatabaseManager

CATEGORY = "bundle"
BUNDLE_KINDS = ("BundleRequestCreated", "Yahoo:goere")
BUNDLE_TTL_MS = 24 * 3600 * 1000
_SETTLED_STATES = frozenset({"ACCEPTED", "REJECTED", "EXPIRED", "INVALIDATED", "UNAVAILABLE"})
_YAHOO_BULK_ID_RE = re.compile(r"bulkrequest_id=(\d+)")


def _loads(raw: Any, default: Any) -> Any:
    try:
        val = json.loads(raw or "")
    except (TypeError, ValueError):
        return default
    return val if isinstance(val, type(default)) else default


def _bundle_id_of(kind: str, args_json: Any, intent_json: Any) -> str:
    if kind == "Yahoo:goere":
        m = _YAHOO_BULK_ID_RE.search(str(_loads(args_json, {}).get("url") or ""))
        return m.group(1) if m else ""
    extra = _loads(intent_json, {}).get("extra")
    return str((extra or {}).get("bundle_id") or "").strip() if isinstance(extra, dict) else ""


def list_bundle_request_todos(
    *,
    account_id: Optional[int] = None,
    kind: Optional[str] = None,
    keyword: Optional[str] = None,
    include_deleted: bool = False,
    platform: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """待办形状的合并购买行（一个请求一行），越早过期的越前。"""
    kinds = [k for k in BUNDLE_KINDS if not kind or k == str(kind).strip()]
    if not kinds:
        return []
    now = int(time.time() * 1000)
    where = [f"n.[kind] IN ({', '.join('?' for _ in kinds)})"]
    params: List[Any] = list(kinds)
    if account_id is not None:
        where.append("n.[account_id] = ?")
        params.append(int(account_id))
    if not include_deleted:
        where.append("COALESCE(n.[mercari_created], 0) >= ?")
        params.append(now - BUNDLE_TTL_MS)
    db = DatabaseManager()
    rows = db.execute_query(
        f"""
        SELECT n.[id], n.[account_id], n.[kind], n.[message],
               COALESCE(n.[item_thumbnail], n.[photo_url]), n.[item_id],
               COALESCE(NULLIF(TRIM(n.[item_name]), ''), s.[name]),
               COALESCE(n.[mercari_created], 0), n.[synced_at], n.[args_json], n.[intent_json],
               a.[account_name]
        FROM [notifications] n
        LEFT JOIN [shop_accounts] a ON a.[id] = n.[account_id]
        LEFT JOIN [on_sale_items] s ON s.[item_id] = n.[item_id]
        WHERE {' AND '.join(where)}
        ORDER BY COALESCE(n.[mercari_created], 0) DESC, n.[id] DESC
        """,
        tuple(params),
    ) or []
    if not rows:
        return []
    cached = {
        (int(r[0]), str(r[1])): r[2:]
        for r in db.execute_query(
            "SELECT [account_id], [bundle_id], [state], [suggested_price], [items_json], "
            "[bundle_expire] FROM [bundle_purchase_requests]"
        ) or []
    }

    want_platform = str(platform or "").strip()
    kw = str(keyword or "").strip().lower()
    seen = set()
    out: List[Dict[str, Any]] = []
    for r in rows:
        nid, aid, row_kind, message, photo, item_id, item_name, created, synced_at = r[:9]
        bundle_id = _bundle_id_of(row_kind, r[9], r[10])
        key = (int(aid), bundle_id)
        if not bundle_id or key in seen:
            continue
        seen.add(key)
        plat = "yahoo" if row_kind == "Yahoo:goere" else "mercari"
        if want_platform and want_platform != plat:
            continue
        state, price, items_json, expire = cached.get(key) or (None, None, None, None)
        items = [i for i in _loads(items_json, []) if isinstance(i, dict)]
        names = [str(i.get("displayName") or "") for i in items]
        if kw and not any(kw in str(v or "").lower() for v in (message, item_id, item_name, *names)):
            continue
        expire_at = int(expire or 0) or int(created) + BUNDLE_TTL_MS
        done = expire_at <= now or str(state or "").strip().upper() in _SETTLED_STATES
        if done and not include_deleted:
            continue
        out.append({
            "id": f"bd-{nid}",
            "source": "bundle_request",
            "notification_id": nid,
            "bundle_id": bundle_id,
            "account_id": aid,
            "platform": plat,
            "uuid": None,
            "kind": row_kind,
            "title": "まとめ買いの相談" if plat == "yahoo" else "まとめ買い依頼",
            "message": message,
            "photo_url": (items[0].get("thumbnail") if items else None) or photo,
            "item_id": item_id,
            "item_name": " / ".join(n for n in names if n) or item_name,
            "sender_id": None,
            "request_count": len(items),
            "price_min": price,
            "price_max": price,
            "mercari_created": created,
            "mercari_updated": created,
            "expire_at": expire_at,
            "synced_at": synced_at,
            "account_name": r[11],
            "is_delete": 1 if done else 0,
        })
    out.sort(key=lambda it: int(it["expire_at"]))
    return out


def mark_bundle_settled(account_id: int, bundle_id: str, state: str) -> None:
    """记下雅虎合并购买的终态（煤炉的由 ``bundle_purchase_decide`` / ``_sync`` 自己写）。

    ``(account_id, bundle_id)`` 是该表唯一的唯一索引，UPSERT 在 MySQL 上也安全。
    """
    DatabaseManager().execute_update(
        "INSERT INTO [bundle_purchase_requests] "
        "([account_id], [bundle_id], [state], [synced_at]) VALUES (?, ?, ?, ?) "
        "ON CONFLICT([account_id], [bundle_id]) DO UPDATE SET "
        "[state] = excluded.[state], [synced_at] = excluded.[synced_at]",
        (int(account_id), str(bundle_id).strip(), state, int(time.time() * 1000)),
    )
