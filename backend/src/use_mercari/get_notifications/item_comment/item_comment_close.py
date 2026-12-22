# -*- coding: utf-8 -*-
"""
关闭账号主 profile 浏览器（前端关闭留言弹窗时调用）。

留言 / 降价弹窗里的抓取与后台任务共用账号的 ``__sync`` 会话，都经账号串行队列；
用户关弹窗时若队列里还有操作在用它就不关（队列空闲后会自动关），否则直接关闭,避免遗留窗口。
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from ....db_manage.models.shop_accounts.shop_account import ShopAccountModel
from ....web_drive.core.account_serial_queue import is_queue_busy, queue_key_for_mercari_account
from ....web_drive.core.manager import get_web_drive_manager
from ....web_drive.core.paths import mercari_automation_key

log = logging.getLogger(__name__)


def _resolve_account_id(account_id: Optional[int]) -> int:
    if account_id is not None:
        acc = ShopAccountModel.find_by_id(id=int(account_id))
        if acc is None:
            raise ValueError(f"煤炉账号 id={account_id} 不存在")
        return int(account_id)
    rows = ShopAccountModel.find_all(
        where="[status] = ?",
        params=("active",),
        order_by="[id] ASC",
        limit=1,
    )
    if not rows:
        raise ValueError("没有可用的煤炉账号（status=active）")
    return int(rows[0].id)


async def close_account_browser(account_id: Optional[int] = None) -> Dict[str, Any]:
    """关闭指定账号的主 profile 浏览器。未运行时不报错；有操作正在用它时不关。"""
    aid = _resolve_account_id(account_id)
    if is_queue_busy(queue_key_for_mercari_account(aid)):
        return {"account_id": int(aid), "closed": False, "skipped": True}
    main_key = mercari_automation_key(int(aid))
    mgr = get_web_drive_manager()
    closed = False
    try:
        result = await mgr.close_session(main_key, force=True)
        closed = bool(result and not result.get("error"))
    except Exception as exc:
        log.warning("[item_comment_close] account_id=%s 关闭失败: %s", aid, exc)
    log.info("[item_comment_close] account_id=%s closed=%s", aid, closed)
    return {"account_id": int(aid), "closed": closed}
