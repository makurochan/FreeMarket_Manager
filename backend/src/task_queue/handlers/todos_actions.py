# -*- coding: utf-8 -*-
"""待办处理弹窗里单条操作的任务处理器（仅煤炉）：
确认发送 / 出码后修改发货方式 / 发送方式改「其他」/ 提交评价 / 确认收货。

原来是前台阻塞请求 + 全屏遮罩，其中三个还带 60 秒前端超时——超时后浏览器仍在后台继续点，
页面却报失败，诱导用户重复提交不可撤回的操作。业务实现仍在既有端点函数里，这里只搬执行位置；
端点抛的 ``HTTPException`` 由 worker 取 ``detail`` 落库，不必在这里转换。

评价 / 发送通知都不可撤回，所以「点了但没读到完成文案」一律落成失败，让人去核对。
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Tuple

from .. import progress
from .todos import _close_todo_browser

log = logging.getLogger(__name__)


def _load_todo(task: Dict[str, Any], what: str) -> Tuple[int, int, Dict[str, Any]]:
    """→ ``(todo_id, account_id, payload)``。

    ``shipped_finalized=1`` = 本地已办完（例如排队期间被「一键好评 / 一键发送」处理掉了），
    直接拒绝，不再去平台上重复点一遍。
    """
    from ...db_manage.models.todos.todo_item import TodoItemModel

    payload = task.get("payload") or {}
    todo_id = int(payload.get("todo_id") or 0)
    if not todo_id:
        raise ValueError(f"{what}任务缺少 todo_id")
    todo = TodoItemModel.find_by_id(id=todo_id)
    if not todo:
        raise RuntimeError(f"待办事项 id={todo_id} 不存在")
    if (getattr(todo, "platform", "") or "mercari").strip().lower() != "mercari":
        raise RuntimeError(f"{what}仅支持煤炉待办")
    if int(getattr(todo, "shipped_finalized", 0) or 0) == 1:
        raise RuntimeError("这条待办已经处理完成，未重复执行")
    return todo_id, int(getattr(todo, "account_id", 0) or 0), payload


async def handle_confirm_ship(task: Dict[str, Any]) -> Dict[str, Any]:
    """「确认发送」：発送通知 → 「発送しました」。

    核验（缓存的 確認符号 / 追跡番号 与页面不一致）不通过时不发送，把两边的值记进详情缓存
    并落成失败；用户再点「确认发送」时弹窗会列出差异，确认后带 ``force`` 重新提交。
    """
    from ...use_mercari.get_to_du_list.transaction_detail._cache import (
        persist_ship_verify_mismatch,
    )
    from ...use_web.todos.units.todos_models import TransactionActionRequest
    from ...use_web.todos.units.todos_sync import finalize_post_shipping_endpoint

    todo_id, aid, payload = _load_todo(task, "确认发送")
    try:
        async with progress.bridge(task["id"], "sync") as jid:
            result = await finalize_post_shipping_endpoint(
                todo_id,
                TransactionActionRequest(progress_job_id=jid, force=bool(payload.get("force"))),
            )
    finally:
        await _close_todo_browser(aid)

    if result.get("verify_mismatch"):
        persist_ship_verify_mismatch(todo_id, result)
        raise RuntimeError(
            "発送確認符号 / 追跡番号 与页面不一致，未发送通知"
            f"（本地 {result.get('cached_confirm_code') or '—'} / {result.get('cached_tracking_no') or '—'}，"
            f"页面 {result.get('page_confirm_code') or '—'} / {result.get('page_tracking_no') or '—'}）。"
            "请打开该待办核对，确认无误后再点「确认发送」。"
        )
    if not result.get("shipped_ok"):
        raise RuntimeError(
            "已操作发送通知，但未检测到发送完成的文案。请到煤炉核对该交易当前状态，避免重复发送。"
        )
    return result


async def handle_submit_review(task: Dict[str, Any]) -> Dict[str, Any]:
    """卖家侧单条评价（取引評価）。"""
    from ...use_web.todos.units.todos_models import SubmitTransactionReviewRequest
    from ...use_web.todos.units.todos_sync import submit_transaction_review_endpoint

    todo_id, aid, payload = _load_todo(task, "提交评价")
    try:
        async with progress.bridge(task["id"], "sync") as jid:
            result = await submit_transaction_review_endpoint(
                todo_id,
                SubmitTransactionReviewRequest(
                    text=str(payload.get("text") or ""),
                    rating=payload.get("rating") or "good",
                    progress_job_id=jid,
                ),
            )
    finally:
        await _close_todo_browser(aid)
    if not result.get("completed"):
        raise RuntimeError(
            "已提交评价，但未检测到「取引が完了しました」。请到煤炉核对该交易当前状态，避免重复提交。"
        )
    return result


async def handle_buyer_receipt(task: Dict[str, Any]) -> Dict[str, Any]:
    """买家侧「确认收货」（受取評価）。"""
    from ...use_web.todos.units.todos_models import SubmitBuyerReceiptRequest
    from ...use_web.todos.units.todos_sync import confirm_buyer_receipt_endpoint

    todo_id, aid, payload = _load_todo(task, "确认收货")
    try:
        async with progress.bridge(task["id"], "sync") as jid:
            result = await confirm_buyer_receipt_endpoint(
                todo_id,
                SubmitBuyerReceiptRequest(
                    text=str(payload.get("text") or ""),
                    rating=payload.get("rating") or "good",
                    progress_job_id=jid,
                ),
            )
    finally:
        await _close_todo_browser(aid)
    if not result.get("completed"):
        raise RuntimeError(
            "已点击「評価を投稿する」，但未能确认评价已提交。请到煤炉核对该交易当前状态，避免重复提交。"
        )
    return result


async def handle_revise_after_qr(task: Dict[str, Any]) -> Dict[str, Any]:
    """出码后「修改发货方式」：作废已发行的发货码，回到可重新选择的状态。"""
    from ...use_web.todos.units.todos_models import TransactionActionRequest
    from ...use_web.todos.units.todos_sync import revise_shipping_after_qr_endpoint

    todo_id, aid, _payload = _load_todo(task, "修改发货方式")
    try:
        async with progress.bridge(task["id"], "sync") as jid:
            return await revise_shipping_after_qr_endpoint(
                todo_id, TransactionActionRequest(progress_job_id=jid)
            )
    finally:
        await _close_todo_browser(aid)


async def handle_change_method(task: Dict[str, Any]) -> Dict[str, Any]:
    """发送方式改为所选类别，改完顺带重抓一次交易详情（弹窗下次打开直接读到新状态）。"""
    from ...use_web.todos.units.todos_models import (
        ChangeShippingMethodRequest,
        TransactionActionRequest,
    )
    from ...use_web.todos.units.todos_sync import (
        confirm_change_shipping_method_endpoint,
        fetch_todo_transaction_detail,
    )

    todo_id, aid, payload = _load_todo(task, "修改发送方式")
    category = str(payload.get("method_category") or "").strip()
    if not category:
        raise ValueError("修改发送方式任务缺少 method_category")
    try:
        async with progress.bridge(task["id"], "sync") as jid:
            result = await confirm_change_shipping_method_endpoint(
                todo_id,
                ChangeShippingMethodRequest(
                    method_category=category,
                    method_label=str(payload.get("method_label") or ""),
                    progress_job_id=jid,
                ),
            )
            try:
                await fetch_todo_transaction_detail(
                    todo_id, TransactionActionRequest(progress_job_id=jid)
                )
            except Exception as exc:  # noqa: BLE001 方式已改好，重抓失败只回报
                log.warning("[task_queue] 改发送方式后重抓详情失败 todo_id=%s：%s", todo_id, exc)
                result["detail_refresh_error"] = str(getattr(exc, "detail", "") or exc)
            return result
    finally:
        await _close_todo_browser(aid)
