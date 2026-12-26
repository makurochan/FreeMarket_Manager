# -*- coding: utf-8 -*-
"""煤炉客户的好差评数 [customer_ratings]：一个客户一行，``user_id`` = ``orders.customer_name``（买家用户 ID）。

纯缓存，由 ``use_mercari/customer_ratings.py`` 从用户主页接口读取并定期刷新，删掉也会重新读回来。
"""

from typing import Any, Dict

from ...base_model import BaseModel


class CustomerRatingModel(BaseModel):
    @classmethod
    def get_table_name(cls) -> str:
        return "customer_ratings"

    @classmethod
    def get_fields(cls) -> Dict[str, Dict[str, Any]]:
        return {
            "id": {"type": "INTEGER", "primary_key": True, "autoincrement": True, "not_null": True},
            # 唯一的唯一索引：写入走 ON CONFLICT(user_id)，见 CLAUDE.md「ON CONFLICT 的表只能有一个唯一索引」
            "user_id": {"type": "TEXT", "not_null": True, "unique": True, "max_length": 32},
            "name": {"type": "TEXT", "not_null": False, "default": None, "max_length": 200},
            "avatar": {"type": "TEXT", "not_null": False, "default": None, "max_length": 300},
            "good": {"type": "INTEGER", "not_null": False, "default": None},
            "bad": {"type": "INTEGER", "not_null": False, "default": None},
            # ok / missing（账号不存在）/ error（没读到，数字保留上次的）
            "status": {"type": "TEXT", "not_null": True, "default": "ok", "max_length": 16},
            # 上次尝试读取的时刻（失败也写，免得一个读不出的用户堵住后面的）
            "fetched_at": {"type": "INTEGER", "not_null": False, "default": None},
        }
