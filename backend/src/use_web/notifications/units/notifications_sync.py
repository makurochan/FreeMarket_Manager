# -*- coding: utf-8 -*-
"""お知らせ通知同步入口（HTTP 层）。"""

import logging
import re
from typing import Any, Dict, Optional

from fastapi import HTTPException

from ....use_mercari.get_notifications.notification.notification_sync import (
    resolve_enabled_account_ids,
    sync_notifications_from_mercari,
)
from ....use_mercari.sync.sync_progress import get_sync_progress
from ....web_drive.core.account_serial_queue import (
    queue_key_for_mercari_account,
    run_mercari_serial_async,
)
from ....web_drive.core.manager import get_web_drive_manager
from ....web_drive.core.paths import mercari_automation_key


log = logging.getLogger(__name__)

# 与 listing_post_progress 相同的安全字符集，避免路径注入
_SYNC_JOB_ID_RE = re.compile(r"^[a-zA-Z0-9_.-]{1,128}$")


def _is_yahoo_account(account_id: int) -> bool:
    """雅虎账号：本模块的煤炉自动化对它无效，调用方须跳过。"""
    try:
        from ....db_manage.models.shop_accounts.shop_account import ShopAccountModel

        acc = ShopAccountModel.find_by_id(id=int(account_id))
        if acc is None:
            return False
        return (str(getattr(acc, "platform", "") or "").strip() or "mercari") == "yahoo"
    except Exception:
        return False


async def _run_then_close(mgr: Any, account_id: int, runner: Any) -> Dict[str, Any]:
    """跑完一个账号立即强制关闭其浏览器，确保与下一账号不重叠（队列层默认 ~10s 后才关），
    消除全局响应文件的串台窗口。在账号串行队列内关，不会掐断排在后面的弹窗抓取。"""
    try:
        return await runner()
    finally:
        try:
            await mgr.close_session(mercari_automation_key(account_id), force=True)
        except Exception as close_exc:  # noqa: BLE001 关闭失败不阻断后续账号
            log.warning(
                "[notification] 关闭 account_id=%s 浏览器失败: %s", account_id, close_exc
            )


async def sync_notifications_core(*, progress_job_id: Optional[str] = None) -> Dict[str, Any]:
    """从煤炉同步所有启用账号（status=active；不要求自动获取开启）的お知らせ通知；按账号串行避免浏览器抢占。

    不占全局同步锁——调用方（任务处理器）自己用 ``sync_lock.begin_waiting`` 排队。
    """
    account_ids = resolve_enabled_account_ids()
    accounts: list[Dict[str, Any]] = []
    inserted = updated = total = 0
    fail_count = 0
    mgr = get_web_drive_manager()
    # 逐个账号严格串行：每个账号 await 完成（抓取 + 写库）后，必须先关闭其浏览器，
    # 再开始下一个账号。通知抓取走单一全局响应文件（请求路径不含 seller_id，
    # 无法区分账号），若两个账号的通知页同时在线会导致响应串台。
    for aid in account_ids:
        try:
            if _is_yahoo_account(aid):
                from ....use_yahoo.notifications import sync_yahoo_notifications

                runner = lambda aid=aid: sync_yahoo_notifications(account_id=aid)
            else:
                runner = lambda aid=aid: sync_notifications_from_mercari(
                    account_id=aid,
                    progress_job_id=progress_job_id,
                )
            stats = await run_mercari_serial_async(
                queue_key_for_mercari_account(aid),
                lambda aid=aid, runner=runner: _run_then_close(mgr, aid, runner),
            )
        except Exception as exc:  # noqa: BLE001 单个账号失败不影响其余账号
            fail_count += 1
            accounts.append({"account_id": aid, "error": str(exc)})
            continue
        inserted += int(stats.get("inserted", 0) or 0)
        updated += int(stats.get("updated", 0) or 0)
        total += int(stats.get("total", 0) or 0)
        accounts.append(stats)

    return {
        "accounts": accounts,
        "account_count": len(account_ids),
        "fail_count": fail_count,
        "inserted": inserted,
        "updated": updated,
        "total": total,
    }


def notifications_sync_progress(job_id: str):
    """通知同步执行过程中轮询当前步骤（与 POST body.progress_job_id 对应）。"""
    jid = (job_id or "").strip()
    if not _SYNC_JOB_ID_RE.fullmatch(jid):
        raise HTTPException(status_code=400, detail="invalid job_id")
    row = get_sync_progress(jid)
    if not row:
        return {"success": True, "data": {"step": None, "label_zh": None, "ts": None}}
    return {"success": True, "data": row}
