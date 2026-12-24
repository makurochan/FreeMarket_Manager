# -*- coding: utf-8 -*-
"""订单页操作的任务处理器：更新列表 / 更新状态 / 单行刷新 / 获取商品说明。"""
from __future__ import annotations

import logging
from typing import Any, Dict

from .. import progress
from ._outcome import check_accounts, check_items

log = logging.getLogger(__name__)


async def handle_sync_new_data(task: Dict[str, Any]) -> Dict[str, Any]:
    """订单「更新列表」。与自动同步循环竞争全局同步锁时**排队等待**，不像 HTTP 入口那样 409。"""
    from ...use_mercari.API import sync_new_data_core
    from ...use_mercari.sync.sync_lock import LABEL_FULL, begin_waiting, end as lock_end

    token = await begin_waiting("task", LABEL_FULL)
    try:
        async with progress.bridge(task["id"], "sync") as jid:
            result = await sync_new_data_core(progress_job_id=jid)
    finally:
        lock_end(token)
    return check_accounts(result, "更新列表")


async def handle_batch_refresh(task: Dict[str, Any]) -> Dict[str, Any]:
    """订单「更新状态」：逐条打开取引页并由 MITM 截获 transaction_evidences/get 回填。"""
    from ...use_mercari.API import batch_refresh_info_core
    from ...use_mercari.sync.sync_lock import LABEL_FULL, begin_waiting, end as lock_end

    payload = task.get("payload") or {}
    token = await begin_waiting("task", LABEL_FULL)
    try:
        async with progress.bridge(task["id"], "sync") as jid:
            result = await batch_refresh_info_core(
                account_id=payload.get("account_id"),
                progress_job_id=jid,
            )
    finally:
        lock_end(token)
    return check_items(result, "更新状态")


async def handle_refresh_one(task: Dict[str, Any]) -> Dict[str, Any]:
    """订单列表单行「刷新」。不占全局同步锁（与原 HTTP 入口一致）。"""
    from ...use_web.orders.units.orders_outbound.refresh import refresh_order_info
    from ...use_web.orders.units.orders_models import RefreshOrderInfoBody

    payload = task.get("payload") or {}
    async with progress.bridge(task["id"], "sync") as jid:
        body = RefreshOrderInfoBody(
            order_no=str(payload.get("order_no") or ""),
            data_user=str(payload.get("data_user") or ""),
            progress_job_id=jid,
        )
        return await refresh_order_info(body)


async def handle_fetch_item_detail(task: Dict[str, Any]) -> Dict[str, Any]:
    """订单列表 / 待办未关联行「获取商品说明」：重读商品说明并按暗号匹配库存（重建出库明细）。不占全局同步锁。"""
    from ...use_web.orders.units.orders_outbound.item_detail import fetch_order_item_detail
    from ...use_web.orders.units.orders_models import FetchOrderItemDetailBody

    payload = task.get("payload") or {}
    aid = payload.get("account_id")
    body = FetchOrderItemDetailBody(
        order_no=str(payload.get("order_no") or ""),
        account_id=int(aid) if aid not in (None, "") else None,
    )
    return await fetch_order_item_detail(body)


async def handle_fetch_history(task: Dict[str, Any]) -> Dict[str, Any]:
    """店铺账号「获取历史数据」：全量导入该账号的历史订单。已有订单时业务函数自己会拒绝。"""
    from ...use_mercari.sync.sync_data import sync_open_orders
    from ...use_mercari.sync.sync_lock import LABEL_FULL, begin_waiting, end as lock_end
    from ...web_drive.core.account_serial_queue import (
        queue_key_for_mercari_account,
        run_mercari_serial_async,
    )

    account_id = int((task.get("payload") or {}).get("account_id") or 0)
    if not account_id:
        raise ValueError("获取历史数据任务缺少 account_id")
    token = await begin_waiting("task", LABEL_FULL)
    try:
        return await run_mercari_serial_async(
            queue_key_for_mercari_account(account_id),
            lambda: sync_open_orders(account_id=account_id),
        )
    finally:
        lock_end(token)


async def handle_send_message(task: Dict[str, Any]) -> Dict[str, Any]:
    """订单详情「回复消息」，按订单平台分派（分派在业务函数里）。"""
    from ...use_web.orders.units.orders_messages import send_order_message
    from ...use_web.orders.units.orders_models import SendOrderMessageBody
    from .todos import _close_todo_browser

    payload = task.get("payload") or {}
    try:
        async with progress.bridge(task["id"], "sync") as jid:
            return await send_order_message(SendOrderMessageBody(
                order_no=str(payload.get("order_no") or ""),
                text=str(payload.get("text") or ""),
                data_user=str(payload.get("data_user") or ""),
                progress_job_id=jid,
            ))
    finally:
        await _close_todo_browser(int(task.get("account_id") or 0))


async def handle_cancel_trade(task: Dict[str, Any]) -> Dict[str, Any]:
    """卖家取消交易：雅虎直接取消，煤炉提交取消申请。已提交但没读回确认的标成「结果不确定」。"""
    from ...use_web.orders.units.orders_cancel import cancel_order_trade
    from .todos import _close_todo_browser

    payload = task.get("payload") or {}
    order_id = int(payload.get("order_id") or 0)
    if not order_id:
        raise ValueError("取消交易任务缺少 order_id")
    try:
        result = await cancel_order_trade(order_id, payload)
    finally:
        await _close_todo_browser(int(task.get("account_id") or 0))
    if result.get("warning"):
        result["submit_uncertain"] = True
    return result
