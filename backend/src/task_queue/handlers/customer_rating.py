# -*- coding: utf-8 -*-
"""客户好差评补全任务处理器：每条任务只查一个客户，下一条由 ``customer_ratings_loop`` 隔 3~5 分钟再排。"""
from __future__ import annotations

import asyncio
from typing import Any, Dict


async def handle_customer_rating(task: Dict[str, Any]) -> Dict[str, Any]:
    from ...use_mercari.customer_ratings import is_enabled_for, refresh_one

    user_id = str((task.get("payload") or {})["user_id"])
    if not await asyncio.to_thread(is_enabled_for, user_id):
        return {"user_id": user_id, "skipped": True}
    return await asyncio.to_thread(refresh_one, user_id)
