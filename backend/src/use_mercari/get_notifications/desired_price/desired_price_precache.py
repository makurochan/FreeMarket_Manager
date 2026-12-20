# -*- coding: utf-8 -*-
"""通知同步后顺带抓取降价请求详情，处理弹窗打开时直接读本地缓存。

候选 = 本账号 24 小时内（煤炉每条请求 24 小时过期）有 ``DesiredPriceOfferCreated`` 通知、
且 ``desired_price_offers`` 没有这件商品或 ``synced_at`` 早于最新那条通知的商品——
同一商品之后又来了新请求，也会重抓一次。处理动作（``record_decision``）同样推进 ``synced_at``，
所以处理过的不会再进候选。

在通知同步那同一个串行队列里跑（``sync_desired_price_from_mercari`` 复用同一个 ``__sync``
会话，只换页面）。失败的不记次数：24 小时窗口一过自然退出候选集。
"""

from __future__ import annotations

import logging
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from ....db_manage.database import DatabaseManager
from ....web_drive.core.mitm_session import MercariLoginRequiredError
from .desired_price_sync import sync_desired_price_from_mercari

log = logging.getLogger(__name__)

PRECACHE_MAX_PER_RUN = 10
_LIVE_WINDOW_MS = 24 * 3600 * 1000


def find_precache_candidates(account_id: int, limit: int = PRECACHE_MAX_PER_RUN) -> List[Tuple[str, int]]:
    """→ ``[(item_id, 最新通知 id)]``，先到期的在前。"""
    open_after = int(time.time() * 1000) - _LIVE_WINDOW_MS
    rows = DatabaseManager().execute_query(
        """
        SELECT n.[item_id], MAX(n.[id])
        FROM [notifications] n
        LEFT JOIN [desired_price_offers] o
               ON o.[account_id] = n.[account_id] AND o.[item_id] = n.[item_id]
        WHERE n.[account_id] = ? AND n.[kind] = 'DesiredPriceOfferCreated'
          AND n.[item_id] IS NOT NULL AND TRIM(n.[item_id]) <> ''
          AND COALESCE(n.[mercari_created], 0) >= ?
        GROUP BY n.[item_id], o.[synced_at]
        HAVING COALESCE(o.[synced_at], 0) < MAX(COALESCE(n.[mercari_created], 0))
        ORDER BY MIN(COALESCE(n.[mercari_created], 0)) ASC
        LIMIT ?
        """,
        (int(account_id), open_after, int(limit)),
    )
    return [(str(r[0]).strip(), int(r[1])) for r in rows or []]


async def precache_desired_prices(
    account_id: int, report: Optional[Callable[[str, str], Any]] = None
) -> Dict[str, Any]:
    """逐件抓取候选商品的降价请求详情；单件失败不影响其余，登录失效则整批停下。"""
    candidates = find_precache_candidates(int(account_id))
    fetched = 0
    failed: List[Dict[str, str]] = []
    for idx, (item_id, notification_id) in enumerate(candidates, start=1):
        if report:
            report("desired_price", f"正在获取降价请求详情（{idx}/{len(candidates)}）…")
        try:
            await sync_desired_price_from_mercari(
                item_id=item_id, account_id=int(account_id), notification_id=notification_id
            )
            fetched += 1
        except MercariLoginRequiredError:
            raise
        except Exception as exc:  # noqa: BLE001 单件失败不影响其余
            log.warning("[desired_price] 预抓失败 account_id=%s item_id=%s: %s", account_id, item_id, exc)
            failed.append({"item_id": item_id, "error": str(exc)})
    return {"candidates": len(candidates), "fetched": fetched, "failed": failed}
