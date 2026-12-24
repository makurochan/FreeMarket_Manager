# -*- coding: utf-8 -*-
"""购入商品页「从煤炉同步」的任务处理器。"""
from __future__ import annotations

from typing import Any, Dict

from .. import progress
from ._outcome import check_accounts


async def handle_sync(task: Dict[str, Any]) -> Dict[str, Any]:
    """购入商品「从煤炉同步」。与自动同步循环竞争全局同步锁时排队等待，不 409。"""
    from ...use_mercari.sync.sync_lock import LABEL_FULL, begin_waiting, end as lock_end
    from ...use_web.purchases.units.purchases_sync import (
        resolve_sync_account_ids,
        sync_purchases_core,
    )

    payload = task.get("payload") or {}
    account_ids = resolve_sync_account_ids(payload.get("account_id"))

    token = await begin_waiting("task", LABEL_FULL)
    try:
        async with progress.bridge(task["id"], "sync") as jid:
            result = await sync_purchases_core(account_ids=account_ids, progress_job_id=jid)
    finally:
        lock_end(token)
    return check_accounts(result, "购入同步")


async def handle_refresh_one(task: Dict[str, Any]) -> Dict[str, Any]:
    """单条购入「获取详情」：打开取引画面重抓。不占全局同步锁，经账号串行队列执行。"""
    from ...use_web.purchases.units.purchases_sync import refresh_purchase_detail_core

    payload = task.get("payload") or {}
    async with progress.bridge(task["id"], "sync"):
        return await refresh_purchase_detail_core(str(payload.get("item_id") or ""))


async def handle_send_message(task: Dict[str, Any]) -> Dict[str, Any]:
    """以买家身份给卖家发留言，发完顺带重抓取引详情（留言列表只认抓回来的那份）。"""
    from ...use_web.purchases.units.purchases_message import (
        PurchaseMessageBody,
        send_purchase_message,
    )
    from ...use_web.purchases.units.purchases_sync import refresh_purchase_detail_core
    from .todos import _close_todo_browser

    payload = task.get("payload") or {}
    item_id = str(payload.get("item_id") or "")
    try:
        result = await send_purchase_message(
            item_id, PurchaseMessageBody(text=str(payload.get("text") or ""))
        )
    finally:
        await _close_todo_browser(int(task.get("account_id") or 0))
    try:
        await refresh_purchase_detail_core(item_id)
    except Exception as exc:  # noqa: BLE001 留言已发出，刷新失败只回报，免得被当成没发而重发
        result = {**(result or {}), "refresh_error": str(getattr(exc, "detail", "") or exc)}
    return result
