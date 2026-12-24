# -*- coding: utf-8 -*-
"""通知页操作的任务处理器（仅煤炉）：同步通知 / 降价请求与合并购买的同意·拒绝 / 商品留言的发送·删除。

降价、合并购买、留言的业务函数自己不排队、共用账号的 ``__sync`` 会话，所以一律在这里包进
账号串行队列——否则会和同账号的同步任务 / 弹窗里的抓取抢同一个标签页。
"""
from __future__ import annotations

from typing import Any, Awaitable, Callable, Dict

from .. import progress
from ._outcome import check_accounts


async def _serial(account_id: int, fn: Callable[[], Awaitable[Dict[str, Any]]]) -> Dict[str, Any]:
    from ...web_drive.core.account_serial_queue import (
        queue_key_for_mercari_account,
        run_mercari_serial_async,
    )

    return await run_mercari_serial_async(queue_key_for_mercari_account(account_id), fn)


def _required(payload: Dict[str, Any], key: str, what: str) -> str:
    val = str(payload.get(key) or "").strip()
    if not val:
        raise ValueError(f"{what}任务缺少 {key}")
    return val


def _account_id(payload: Dict[str, Any], what: str) -> int:
    aid = int(payload.get("account_id") or 0)
    if not aid:
        raise ValueError(f"{what}任务缺少 account_id")
    return aid


async def handle_sync(task: Dict[str, Any]) -> Dict[str, Any]:
    """通知同步（全部启用账号）。与自动同步竞争全局同步锁时排队等待，不 409。"""
    from ...use_mercari.sync.sync_lock import LABEL_FULL, begin_waiting, end as lock_end
    from ...use_web.notifications.units.notifications_sync import sync_notifications_core

    token = await begin_waiting("task", LABEL_FULL)
    try:
        async with progress.bridge(task["id"], "sync") as jid:
            result = await sync_notifications_core(progress_job_id=jid)
    finally:
        lock_end(token)
    return check_accounts(result, "通知同步")


_STATE_ZH = {"ACCEPTED": "已同意", "REJECTED": "已拒绝", "EXPIRED": "已过期"}


def _require_state(result: Dict[str, Any], action: str) -> Dict[str, Any]:
    """页面上的结局与所选动作不符（对方撤回 / 过期 / 已被另一种方式处理）→ 任务落失败。"""
    wanted = "ACCEPTED" if action.lower() == "accept" else "REJECTED"
    state = result.get("state")
    if not result.get("submit_uncertain") and state != wanted:
        shown = result.get("skipped_reason") or _STATE_ZH.get(str(state), state)
        raise RuntimeError(f"未按所选执行：煤炉页面显示这条请求「{shown}」")
    return result


async def handle_price_offer(task: Dict[str, Any]) -> Dict[str, Any]:
    """同意 / 拒绝某一条降价请求。

    页面上这条已是别的结局（对方撤回 / 过期 / 已被另一种方式处理）时没有执行所选动作：
    本地状态已按页面更正，但任务要落失败，不能显示成「同意成功」。
    """
    from ...use_mercari.get_notifications.desired_price.desired_price_decide import (
        decide_desired_price,
    )

    payload = task.get("payload") or {}
    aid = _account_id(payload, "降价请求")
    item_id = _required(payload, "item_id", "降价请求")
    offer_key = _required(payload, "offer_key", "降价请求")
    action = _required(payload, "action", "降价请求")
    async with progress.bridge(task["id"], "sync") as jid:
        result = await _serial(aid, lambda: decide_desired_price(
            item_id=item_id, account_id=aid, action=action,
            offer_key=offer_key, progress_job_id=jid,
        ))
    return _require_state(result, action)


async def handle_bundle(task: Dict[str, Any]) -> Dict[str, Any]:
    """同意 / 拒绝合并购买请求。"""
    from ...use_mercari.get_notifications.bundle_purchase.bundle_purchase_decide import (
        decide_bundle_purchase,
    )

    payload = task.get("payload") or {}
    aid = _account_id(payload, "合并购买")
    bundle_id = _required(payload, "bundle_id", "合并购买")
    action = _required(payload, "action", "合并购买").lower()
    shipping = {
        k: (str(payload.get(k) or "").strip() or None)
        for k in ("shipping_payer", "shipping_method", "shipping_from", "shipping_days")
    }
    missing = [k for k, v in shipping.items() if not v]
    if action == "accept" and missing:
        raise ValueError(f"承诺前必须填写以下字段: {', '.join(missing)}")
    async with progress.bridge(task["id"], "sync") as jid:
        result = await _serial(aid, lambda: decide_bundle_purchase(
            bundle_id=bundle_id, account_id=aid, action=action, progress_job_id=jid, **shipping,
        ))
    return _require_state(result, action)


def _comment_result(result: Dict[str, Any]) -> Dict[str, Any]:
    """去掉整页留言；没能读回核对的标成「结果不确定」（任务页据此显示橙色）。"""
    out = {k: v for k, v in result.items() if k not in ("item", "comments")}
    if not out.get("verified"):
        out["submit_uncertain"] = True
    return out


async def handle_comment_post(task: Dict[str, Any]) -> Dict[str, Any]:
    from ...use_mercari.get_notifications.item_comment.item_comment_post import post_item_comment

    payload = task.get("payload") or {}
    aid = _account_id(payload, "发送留言")
    item_id = _required(payload, "item_id", "发送留言")
    message = _required(payload, "message", "发送留言")
    async with progress.bridge(task["id"], "sync") as jid:
        return _comment_result(await _serial(aid, lambda: post_item_comment(
            item_id=item_id, message=message, account_id=aid, progress_job_id=jid,
        )))


async def handle_comment_delete(task: Dict[str, Any]) -> Dict[str, Any]:
    from ...use_mercari.get_notifications.item_comment.item_comment_delete import (
        delete_item_comment,
    )

    payload = task.get("payload") or {}
    aid = _account_id(payload, "删除留言")
    item_id = _required(payload, "item_id", "删除留言")
    comment_id = _required(payload, "comment_id", "删除留言")
    message = _required(payload, "message", "删除留言")
    return _comment_result(await _serial(aid, lambda: delete_item_comment(
        item_id=item_id, comment_id=comment_id, message=message, account_id=aid,
    )))
