# -*- coding: utf-8 -*-
"""「待回复」按交易合并的口径（两个平台共用）。

平台对买家的每条留言各发一条待办，同一笔交易会有多行；列表只显示其中最新的一行，
该行处理完时，比它旧的同交易行一起收尾——否则它们会接着冒出来。
"""

import time
from typing import Any

from ...database import DatabaseManager

WAIT_REPLY_KINDS = ("IncomingMessage", "YahooIncomingMessage")

_KINDS_SQL = "(" + ", ".join(f"'{k}'" for k in WAIT_REPLY_KINDS) + ")"


def _newer_sql(a: str, b: str) -> str:
    """a 比 b 新：先比平台更新时刻，相同再比 id（同一分钟内的两条留言时刻可能相等）。"""
    ta, tb = (f"COALESCE({x}.[mercari_updated], {x}.[mercari_created], 0)" for x in (a, b))
    return f"({ta} > {tb} OR ({ta} = {tb} AND {a}.[id] > {b}.[id]))"


#: ``todo_items t`` 是重复的待回复行：同账号同商品还有更新的未完成待回复
WAIT_REPLY_DUP_COND = (
    f"IFNULL(t.[kind], '') IN {_KINDS_SQL}"
    " AND COALESCE(t.[is_delete], 0) = 0"
    " AND IFNULL(t.[item_id], '') != ''"
    " AND EXISTS (SELECT 1 FROM [todo_items] w"
    " WHERE w.[account_id] = t.[account_id] AND w.[item_id] = t.[item_id]"
    f" AND w.[kind] IN {_KINDS_SQL} AND COALESCE(w.[is_delete], 0) = 0"
    f" AND {_newer_sql('w', 't')})"
)


def finalize_older_wait_replies(todo: Any) -> int:
    """``todo`` 处理完后，把同交易里不比它新的待回复一起软删（置防复活标记）。

    处理期间新同步进来的留言比它新，用户还没看过，保留。
    """
    item_id = str(getattr(todo, "item_id", "") or "").strip()
    if not item_id:
        return 0
    ts = int(getattr(todo, "mercari_updated", None) or getattr(todo, "mercari_created", None) or 0)
    return DatabaseManager().execute_update(
        "UPDATE [todo_items] SET [is_delete] = 1, [shipped_finalized] = 1, [synced_at] = ? "
        f"WHERE [account_id] = ? AND [item_id] = ? AND [kind] IN {_KINDS_SQL} "
        "AND COALESCE([is_delete], 0) = 0 "
        "AND COALESCE([mercari_updated], [mercari_created], 0) <= ?",
        (int(time.time() * 1000), int(todo.account_id), item_id, ts),
    )
