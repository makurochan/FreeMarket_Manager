# -*- coding: utf-8 -*-
"""客户（煤炉订单的买家）好差评数的后台补全。

买家 ID 早就随订单存在 ``orders.customer_name``。要能按差评筛选 / 排序就得先有全部客户的数字，
所以读公开的用户主页接口存进 ``customer_ratings``。雅虎的买家 ID 是打码的，查不了。

**频率是硬要求：每 3~5 分钟（随机）只查一个客户**，新客户、历史客户、定期刷新都算在内。
后台循环（``customer_ratings_loop``）按上一次实际读取的时刻（落库，重启不清零）算间隔，到点排一条
``system.customer_rating`` 任务；执行在任务队列的公开查询通道，不占浏览器通道。
还没读过的客户先读（最近购买的在前，所以新客户自动排到最前），都读过了才刷新 7 天前的。

开关在店铺账号上（``shop_accounts.customer_rating``，默认关），只补开启账号的买家；店铺账号页「一键暂停同步」
会一起关掉。账号的「不进行获取时间段」同样生效。多个账号开启也共用同一个 3~5 分钟的间隔。
"""
from __future__ import annotations

import asyncio
import logging
import random
import time
from datetime import datetime
from typing import Any, Dict, List, Optional

from ..db_manage.database import DatabaseManager
from ..db_manage.models.shop_accounts.shop_account import ShopAccountModel
from .public_api import MercariPublicApiError
from .user_reviews import fetch_user_profile

log = logging.getLogger(__name__)

#: 煤炉订单里有买家 ID 的行
CUSTOMER_WHERE = "COALESCE(o.[platform], '') <> 'yahoo' AND COALESCE(o.[customer_name], '') <> ''"

_REFRESH_SEC = 7 * 86400
_RETRY_SEC = 6 * 3600
#: 两次读取之间的随机间隔（秒）
_GAP_SEC = (180, 300)


def _enabled_sellers() -> List[str]:
    """当前允许补全的账号的卖家 ID：启用中、开关开启、不在暂停时间段内。"""
    from ..mercari_auto_fetch_loop import _account_in_pause_window

    now = datetime.now()
    return [
        sid
        for a in ShopAccountModel.find_all()
        if (sid := str(a.seller_id or "").strip())
        and a.status == "active"
        and a.customer_rating
        and not _account_in_pause_window(a, now)
    ]


def is_enabled_for(user_id: str) -> bool:
    """该客户是否还属于某个开启中的账号——任务排队期间可能刚点了「一键暂停同步」。"""
    sellers = _enabled_sellers()
    if not sellers:
        return False
    return bool(DatabaseManager().execute_query(
        f"SELECT 1 FROM [orders] o WHERE {CUSTOMER_WHERE} AND o.[customer_name] = ? "
        f"AND TRIM(o.[data_user]) IN ({', '.join('?' * len(sellers))}) LIMIT 1",
        (user_id, *sellers),
    ))


def _next_candidate() -> Optional[str]:
    sellers = _enabled_sellers()
    if not sellers:
        return None
    now = int(time.time())
    rows = DatabaseManager().execute_query(
        f"""
        SELECT o.[customer_name]
        FROM [orders] o
        LEFT JOIN [customer_ratings] r ON r.[user_id] = o.[customer_name]
        WHERE {CUSTOMER_WHERE}
          AND TRIM(o.[data_user]) IN ({', '.join('?' * len(sellers))})
          AND COALESCE(r.[fetched_at], 0) < CASE WHEN r.[status] = 'error' THEN ? ELSE ? END
        GROUP BY o.[customer_name]
        ORDER BY CASE WHEN MAX(r.[fetched_at]) IS NULL THEN 0 ELSE 1 END,
                 MAX(COALESCE(o.[purchase_time], 0)) DESC
        LIMIT 1
        """,
        (*sellers, now - _RETRY_SEC, now - _REFRESH_SEC),
    )
    return rows[0][0] if rows else None


def refresh_one(user_id: str) -> Dict[str, Any]:
    """读一个客户并写库。没读到（断网 / 被限流）抛异常，任务记为失败；该客户 6 小时后再试。"""
    db = DatabaseManager()
    now = int(time.time())
    try:
        p = fetch_user_profile(user_id)
    except MercariPublicApiError as e:
        status = "missing" if e.status == 404 else "error"
        db.execute_update(
            "INSERT INTO [customer_ratings] ([user_id], [status], [fetched_at]) VALUES (?, ?, ?) "
            "ON CONFLICT([user_id]) DO UPDATE SET [status] = excluded.[status], [fetched_at] = excluded.[fetched_at]",
            (user_id, status, now),
        )
        if status == "error":
            raise
        return {"user_id": user_id, "status": status}
    db.execute_update(
        "INSERT INTO [customer_ratings] ([user_id], [name], [avatar], [good], [bad], [status], [fetched_at]) "
        "VALUES (?, ?, ?, ?, ?, 'ok', ?) "
        "ON CONFLICT([user_id]) DO UPDATE SET [name] = excluded.[name], [avatar] = excluded.[avatar], "
        "[good] = excluded.[good], [bad] = excluded.[bad], [status] = excluded.[status], "
        "[fetched_at] = excluded.[fetched_at]",
        (user_id, p["name"], p["avatar"], p["good"], p["bad"], now),
    )
    return {"user_id": user_id, "status": "ok", "good": p["good"], "bad": p["bad"]}


def _since_last_fetch() -> float:
    last = DatabaseManager().execute_query("SELECT MAX([fetched_at]) FROM [customer_ratings]")[0][0]
    return time.time() - (last or 0)


def _enqueue_next() -> None:
    from ..task_queue import TaskDuplicateError, submit_task
    from ..task_queue.registry import SYSTEM_CUSTOMER_RATING

    user_id = _next_candidate()
    if not user_id:
        return
    # 一天三百多条，成功的留着只会把任务页刷满；失败的保留，好看原因
    DatabaseManager().execute_update(
        "DELETE FROM [task_queue] WHERE [task_type] = ? AND [status] = 'success'", (SYSTEM_CUSTOMER_RATING,)
    )
    try:
        submit_task(task_type=SYSTEM_CUSTOMER_RATING, payload={"user_id": user_id})
    except TaskDuplicateError:
        pass


async def customer_ratings_loop() -> None:
    while True:
        gap = random.uniform(*_GAP_SEC)
        await asyncio.sleep(gap)
        try:
            # 上一条可能在队列里等过，按它实际读取的时刻再补足间隔
            while (passed := await asyncio.to_thread(_since_last_fetch)) < gap:
                await asyncio.sleep(gap - passed)
            await asyncio.to_thread(_enqueue_next)
        except Exception:  # noqa: BLE001 循环不能死
            log.exception("[customer_ratings] 排队失败")
