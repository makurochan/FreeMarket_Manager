# -*- coding: utf-8 -*-
"""煤炉订单的买家昵称（``orders.buyer_name``）。

``items/get_items`` 的 ``buyer.name`` 恒为占位符 ``dont-use-this``（``seller.name`` 也是），
不能用；取引凭证接口只给买家 ID。真名只出现在两处，都已在本地库里，不用另外抓：

- 交易留言的发信人昵称（``transaction_messages.sender_name``）
- 待发货待办的文案「〇〇さんが「商品名」を購入しました」

两者可能晚于订单入库，所以订单入库、新待发货待办到达、留言落库三处都调 :func:`fill_buyer_name`。
只填空值、写一次不再改；都取不到就留空，前端退回显示买家 ID。
"""

from __future__ import annotations

import logging
import re
from typing import Optional

from ...db_manage.database import DatabaseManager

log = logging.getLogger(__name__)

# コンビニ/ATM 払い的待办到付款后才来，文案是「…」の支払いを完了しました
_PURCHASE_TODO_RE = re.compile(
    r"^(.+?)さんが「.*」(?:を購入しました|の支払いを完了しました)", re.DOTALL
)


def buyer_name_from_todo_message(message: Optional[str]) -> Optional[str]:
    m = _PURCHASE_TODO_RE.match(message or "")
    return (m.group(1).strip() or None) if m else None


def resolve_buyer_name(order_no: str, buyer_id: Optional[str]) -> Optional[str]:
    """本单留言 → 本单待办 → 同一买家在其他订单的留言（取最近一条）。

    留言按买家 ID 认人，不用 ``load_order_buyer_name``：它在没有买家留言时会退回卖家的名字。
    """
    db = DatabaseManager()
    uid = (buyer_id or "").strip()
    messages = (
        db.execute_query(
            "SELECT [order_no], [sender_name] FROM [transaction_messages] "
            "WHERE [user_id] = ? AND TRIM(COALESCE([sender_name], '')) <> '' "
            "ORDER BY COALESCE([created_ms], 0) DESC, [id] DESC",
            (uid,),
        )
        if uid
        else []
    )
    for ono, name in messages:
        if ono == order_no:
            return name.strip()
    for (message,) in db.execute_query(
        "SELECT [message] FROM [todo_items] WHERE [item_id] = ? ORDER BY [id] DESC",
        (order_no,),
    ):
        name = buyer_name_from_todo_message(message)
        if name:
            return name
    return messages[0][1].strip() if messages else None


def fill_buyer_name(order_no: str) -> None:
    """煤炉订单还没有买家昵称时补上；失败只记日志，不影响调用方的同步。"""
    try:
        db = DatabaseManager()
        rows = db.execute_query(
            "SELECT [customer_name] FROM [orders] WHERE [order_no] = ? "
            "AND COALESCE([platform], '') <> 'yahoo' AND COALESCE([buyer_name], '') = ''",
            (order_no,),
        )
        if not rows:
            return
        name = resolve_buyer_name(order_no, rows[0][0])
        if name:
            db.execute_update(
                "UPDATE [orders] SET [buyer_name] = ? "
                "WHERE [order_no] = ? AND COALESCE([buyer_name], '') = ''",
                (name, order_no),
            )
    except Exception as exc:  # noqa: BLE001
        log.warning("[buyer_name] 补买家昵称失败 order_no=%s: %s", order_no, exc)
